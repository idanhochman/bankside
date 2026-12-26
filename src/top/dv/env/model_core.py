"""The reference model's functional core: state, written flags, decode and
what one slot does, with no timing. Owner: DV.

Written from the spec (src/top/doc/: the programmer's guide, the theory of
operation, interfaces.md, the ISA yaml) and pcu_ctrl's doc for the fetch
([CTRL-6] to [CTRL-9], which carry out [TOP-ISA-3], [TOP-ISA-4],
[TOP-ISA-8], [TOP-ISA-12], [TOP-ISA-24], [TOP-ISA-26], [TOP-ISA-27] in one
place). Decode goes through isa.py, which reads the yaml; nothing about the
encoding is written here. The plan is src/top/dv/unit_testplan.md, "The
reference model's interface".

The pieces are separate so that the cycle-level model (#115) can put each
one in its pipeline stage without rewriting it:

    plan_slot(ctl, crf)       S1: the fetch, the JUMP resolution and the slot's
                              kind; the next control state, not yet applied
    Control.apply(plan)       the control registers at the edge ending S1
    decode_op(word)           what a legal MOV, FILL, ADD, MUL, MAD or MAC
                              reads and writes
    read_sources(op, ...)     S2: the source reads (register files, bank data)
    mult_stage(op, vals)      S3: the product of MUL, MAD, MAC
    add_stage(op, vals, prod, acc)
                              S4: the sum of ADD, MAD, MAC; MOV's result
    result_write(op, value)   S5: the register-file or bank write it makes

`model.py` drives these; with `Model(inorder=True)` every slot runs them
all in the cycle after its trigger.
"""
from dataclasses import dataclass

import isa
import fp16_lane as fp

CRF_ENTRIES = 32                       # theory_of_operation.md, Register files
PC_MOD = CRF_ENTRIES                   # [TOP-ISA-8]: PC + 1 wraps from 31 to 0

# Register files: operand name -> (entries, width in bits), from the yaml;
# the CRF from the theory of operation's table (32 x 32-bit).
FILE_SHAPE = {n: (b["entries"], b["width"]) for n, b in isa.RAW["operands"].items()
              if b["kind"] in ("grf", "srf")}
FILE_SHAPE["CRF"] = (CRF_ENTRIES, isa.WIDTH)
FILES = tuple(FILE_SHAPE)

# [TOP-IF-9]: configuration and debug select codes. 0 to 3 are the operand
# codes of the four files, 7 the CRF; 4 to 6 select nothing.
SEL_CODES = {isa.OPERANDS[n]: n for n in FILE_SHAPE if n != "CRF"}
SEL_CODES[7] = "CRF"
FILE_SEL = {n: c for c, n in SEL_CODES.items()}

BANK_SEL = {"EVEN_BANK": 0, "ODD_BANK": 1}    # bank_rd_sel / bank_wr_sel ([TOP-IF-2])

_JUMP = isa.OPCODES["JUMP"]
_NOP = isa.OPCODES["NOP"]
_EXIT = isa.OPCODES["EXIT"]


def opcode(word):
    return isa.get(word, "control", "opcode")


# ------------------------------------------------------------------ state


class RegFiles:
    """The five register files. An entry holds None until it is first
    written: None is the written flag clear ([TOP-ARCH-5]). The model
    doesn't know a never-written entry's value ([TOP-ARCH-9])."""

    def __init__(self):
        self.v = {f: [None] * n for f, (n, _) in FILE_SHAPE.items()}

    def written(self, f, i):
        return self.v[f][i] is not None

    def get(self, f, i):
        return self.v[f][i]

    def set(self, f, i, value):
        """A write that takes effect: the entry and its flag ([TOP-ARCH-5]).
        The bits above the file's width are dropped ([TOP-IF-10])."""
        self.v[f][i] = int(value) & ((1 << FILE_SHAPE[f][1]) - 1)


@dataclass
class Control:
    """The control state of [TOP-ISA-3], [TOP-ISA-12] and [TOP-ISA-24]
    ([CTRL-4]'s registers), plus one value the hardware doesn't keep:
    `loop_set_pc`, the PC of the JUMP whose resolution last set
    `loop_active` from 0 to 1, for the run-time [TOP-ISA-6] check of
    "JUMP rules: the text and the run" (#115 reports it)."""
    pc: int = 0
    loop_active: int = 0
    loop_cnt: int = 0
    nop_cnt: int = 0
    err_illegal: int = 0
    loop_set_pc: int | None = None

    def reset(self):
        """[TOP-IF-4]: PC, loop state, NOP counter and err_illegal cleared."""
        self.pc = self.loop_active = self.loop_cnt = self.nop_cnt = self.err_illegal = 0
        self.loop_set_pc = None

    def apply(self, plan):
        """The edge that ends the slot's cycle ([CTRL-9], [CTRL-10])."""
        for k, v in plan.next.items():
            setattr(self, k, v)

    def snapshot(self):
        return dict(pc=self.pc, loop_active=self.loop_active, loop_cnt=self.loop_cnt,
                    nop_cnt=self.nop_cnt, err_illegal=self.err_illegal,
                    loop_set_pc=self.loop_set_pc)


# ------------------------------------------------------------------ decode


@dataclass(frozen=True)
class Operand:
    name: str                 # GRF_A, GRF_B, SRF_M, SRF_A, EVEN_BANK, ODD_BANK
    idx: int | None           # None for a bank ([TOP-ISA-9])

    @property
    def kind(self):
        return isa.OPERAND_KIND[self.name]

    def __str__(self):
        return self.name if self.idx is None else f"{self.name}[{self.idx}]"


@dataclass(frozen=True)
class Op:
    """A legal MOV, FILL, ADD, MUL, MAD or MAC, decoded."""
    word: int
    name: str
    dst: Operand
    srcs: tuple               # src0, src1 (ALU), and MAD's addend SRF_A[SRC1#]
    relu: bool                # MOV's R ([TOP-ISA-30]); always False for FILL

    @property
    def reads(self):
        """The register-file entries read in S2, as (file, index): every
        source but a bank. MAC's accumulator is read in S4 (`acc`)."""
        return tuple((s.name, s.idx) for s in self.srcs if s.kind != "bank")

    @property
    def acc(self):
        """MAC's accumulator, GRF_B[DST#] ([TOP-ISA-21]), or None."""
        return ("GRF_B", self.dst.idx) if self.name == "MAC" else None

    @property
    def bank_read(self):
        """bank_rd_sel of the bank source, or None ([TOP-IF-2], [TOP-ARCH-7])."""
        for s in self.srcs:
            if s.kind == "bank":
                return BANK_SEL[s.name]
        return None

    @property
    def bank_write(self):
        """bank_wr_sel of a bank store, or None ([TOP-ARCH-8])."""
        return BANK_SEL[self.dst.name] if self.dst.kind == "bank" else None

    def __str__(self):
        m = self.name + ("(RELU)" if self.relu else "")
        return f"{m} " + ", ".join(str(o) for o in (self.dst,) + self.srcs)


_op_cache = {}


def decode_op(word):
    """The Op of a legal data or ALU word, or None for any other word
    (control words, illegal words). Ignored fields play no part
    ([TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16])."""
    if word in _op_cache:
        return _op_cache[word]
    op = None
    d = isa.decode(word)
    if d.name is not None and d.format != "control" and isa.legality(word)[0]:
        f = d.fields

        def opnd(fld):
            name = d.ops[fld]
            return Operand(name, None if isa.is_bank(name) else f[fld + "_idx"])

        srcs = [opnd("src0")]
        if "src1" in d.ops:
            srcs.append(opnd("src1"))
        if d.name == "MAD":
            # [TOP-ISA-20]: the addend is SRF_A[SRC1#], whatever src1 is.
            srcs.append(Operand("SRF_A", f["src1_idx"]))
        relu = bool(isa.INSTRS[d.name].relu == "allowed" and f["relu"])
        op = Op(word, d.name, opnd("dst"), tuple(srcs), relu)
    _op_cache[word] = op
    return op


# ------------------------------------------------------------------ S1: the slot

# Slot kinds, as pcu_ctrl's [CTRL-8] names them (the first that applies).
NOPSLOT, ILLJ, HOLD, ILL, NOP, EXIT, OP = "NOPSLOT", "ILLJ", "HOLD", "ILL", "NOP", "EXIT", "OP"


@dataclass(frozen=True)
class SlotPlan:
    kind: str
    pc: int | None            # the slot's PC p; None for HOLD (it issues no word)
    word: int | None          # the word issued; None for NOPSLOT and HOLD
    op: Op | None             # for kind OP
    jump_pc: int | None       # the PC of the JUMP the slot resolved, or None
    jump_from_active: int | None   # loop_active when that JUMP was resolved
    hold_pc: int | None       # HOLD: the PC of the JUMP held over ([TOP-ISA-27])
    crf_reads: tuple          # the CRF entries whose words the slot used
    next: dict                # the control state after the slot's edge


def _inc(p):
    return (p + 1) % PC_MOD


def plan_slot(ctl, crf):
    """What a slot issues and the control state it leaves, from the state
    `ctl` held during the cycle and `crf(i)`, the word at CRF[i] (None if
    never written: the caller reports it, and the word is taken as 0).
    Pure: nothing is changed. [CTRL-7], [CTRL-8], [CTRL-9]."""
    nxt = ctl.snapshot()
    pc = ctl.pc
    if ctl.nop_cnt != 0:                                   # [TOP-ISA-12]
        nxt.update(nop_cnt=ctl.nop_cnt - 1, pc=_inc(pc) if ctl.nop_cnt == 1 else pc)
        return SlotPlan(NOPSLOT, pc, None, None, None, None, None, (), nxt)

    reads = [pc]
    w0 = crf(pc) or 0
    jump_pc = jump_from_active = None
    p, w = pc, w0
    if opcode(w0) == _JUMP:
        imm0 = isa.get(w0, "control", "imm0")
        imm1 = isa.get(w0, "control", "imm1")
        if imm0 == 0 or imm0 > pc:                         # [TOP-ISA-26]: one-slot NOP
            nxt.update(pc=_inc(pc), err_illegal=1)
            return SlotPlan(ILLJ, pc, w0, None, None, None, None, tuple(reads), nxt)
        # [TOP-ISA-3] (with [TOP-ISA-13] and [TOP-ISA-28]): the loop-state table.
        jump_pc, jump_from_active = pc, ctl.loop_active
        if not ctl.loop_active:
            taken = imm1 >= 1
            if taken:
                nxt.update(loop_active=1, loop_cnt=imm1 - 1, loop_set_pc=pc)
        elif ctl.loop_cnt != 0:
            taken = True
            nxt.update(loop_cnt=ctl.loop_cnt - 1)
        else:
            taken = False
            nxt.update(loop_active=0)
        # [TOP-ISA-4], [CTRL-7]: the word it leads to, fetched in the same slot;
        # PC + 1 modulo 32 when not taken.
        a1 = pc - imm0 if taken else _inc(pc)
        reads.append(a1)
        w1 = crf(a1) or 0
        if opcode(w1) == _JUMP:                            # [TOP-ISA-27]: NOP 1, hold it over
            nxt.update(pc=a1)
            return SlotPlan(HOLD, None, None, None, jump_pc, jump_from_active, a1,
                            tuple(reads), nxt)
        p, w = a1, w1

    plan = dict(pc=p, word=w, jump_pc=jump_pc, jump_from_active=jump_from_active,
                hold_pc=None, crf_reads=tuple(reads))
    if not isa.legality(w, p)[0]:                          # [TOP-ISA-24]
        nxt.update(pc=_inc(p), err_illegal=1)
        return SlotPlan(ILL, op=None, next=nxt, **plan)
    code = opcode(w)
    if code == _NOP:                                       # [TOP-ISA-12]
        n = max(isa.get(w, "control", "imm0"), 1)
        nxt.update(pc=_inc(p) if n == 1 else p, nop_cnt=n - 1)
        return SlotPlan(NOP, op=None, next=nxt, **plan)
    if code == _EXIT:                                      # [TOP-ISA-5]: wins over the JUMP
        nxt.update(pc=0, loop_active=0, loop_cnt=0)
        return SlotPlan(EXIT, op=None, next=nxt, **plan)
    nxt.update(pc=_inc(p))                                 # [TOP-ISA-8]
    return SlotPlan(OP, op=decode_op(w), next=nxt, **plan)


# ------------------------------------------------------------------ S2 to S5: the datapath


def read_sources(op, rf, bank_data):
    """S2: each source's value, in `op.srcs` order: a 16-lane uint16 array
    for a GRF entry or the bank column (`bank_data`, a 256-bit int), an int
    for an SRF entry. Returns (values, unwritten): `unwritten` lists the
    entries read whose written flag is clear ([TOP-ARCH-5]); they read as 0
    here, and the caller stops predicting."""
    vals, unwritten = [], []
    for s in op.srcs:
        if s.kind == "bank":
            if bank_data is None:
                raise ValueError(f"{op}: no bank_rd_data in the cycle after the read")
            vals.append(fp.lanes(bank_data))
            continue
        v = rf.get(s.name, s.idx)
        if v is None:
            unwritten.append((s.name, s.idx))
            v = 0
        vals.append(fp.lanes(v) if s.kind == "grf" else v)
    return vals, unwritten


def _vec(v):
    """A source as 16 lanes: an SRF value is broadcast ([TOP-ISA-11])."""
    return fp.broadcast(v) if isinstance(v, int) else v


def mult_stage(op, vals):
    """S3: round(src0 × src1) for MUL, MAD and MAC ([TOP-FP-2], [TOP-FP-3]);
    None for the others."""
    if op.name in ("MUL", "MAD", "MAC"):
        return fp.mul(_vec(vals[0]), _vec(vals[1]))
    return None


def add_stage(op, vals, prod, acc=None):
    """S4: the result, from the S2 values `vals`, the S3 product `prod` and,
    for MAC, `acc`, the accumulator's 16 lanes read in S4 ([TOP-HAZ-2]).
    MOV and FILL copy bits ([TOP-FP-9]), with ReLU for MOV(RELU)
    ([TOP-FP-8], [TOP-ISA-30]); ADD is round(src0 + src1); MAD adds the
    SRF_A addend to the rounded product, MAC the rounded product to the
    accumulator ([TOP-FP-3]). Returns 16 lanes, or an int for an SRF
    destination."""
    if op.name in ("MOV", "FILL"):
        src = vals[0]
        if op.dst.kind == "srf":
            # [TOP-ISA-29]: GRF -> SRF takes lane 0; ReLU after it ([TOP-ISA-30]).
            v = src if isinstance(src, int) else int(src[0])
            return int(fp.relu([v])[0]) if op.relu else v
        v = _vec(src)                                      # SRF -> GRF: broadcast
        return fp.relu(v) if op.relu else v
    if op.name == "ADD":
        return fp.add(_vec(vals[0]), _vec(vals[1]))
    if op.name == "MUL":
        return prod
    if op.name == "MAD":
        return fp.add(prod, _vec(vals[2]))                 # + SRF_A[SRC1#], broadcast
    if op.name == "MAC":
        return fp.add(acc, prod)
    raise ValueError(op.name)


@dataclass(frozen=True)
class Result:
    """S5: the write a slot makes. `file`/`idx` for a register file,
    `bank_sel` for a bank store (the row and column are the slot's own
    trigger's, [TOP-ARCH-8], which the caller carries)."""
    value: int                 # 256-bit, or 16-bit for an SRF
    file: str | None = None
    idx: int | None = None
    bank_sel: int | None = None


def result_write(op, value):
    """S5: the destination's write ([TOP-PIPE-1]: every write in S5)."""
    v = value if isinstance(value, int) else fp.pack(value)
    if op.dst.kind == "bank":
        return Result(v, bank_sel=op.bank_write)
    return Result(v, file=op.dst.name, idx=op.dst.idx)


def execute(op, rf, bank_data):
    """A whole slot's datapath, S2 to S5, with no timing: returns (Result,
    unwritten entries read, the MAC accumulator included)."""
    vals, unwritten = read_sources(op, rf, bank_data)
    prod = mult_stage(op, vals)
    acc = None
    if op.acc is not None:
        a = rf.get(*op.acc)
        if a is None:
            unwritten.append(op.acc)
            a = 0
        acc = fp.lanes(a)
    return result_write(op, add_stage(op, vals, prod, acc)), unwritten
