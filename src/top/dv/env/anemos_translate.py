"""ANEMOS kernels translated into bankside kernels, with the exclusions. Owner: DV.

Written to the system testplan, "ANEMOS kernel translation (VER-2)"
(src/top/dv/README.md), and to the unit testplan's "Translator, streams and
runner" (src/top/dv/unit_testplan.md), from the spec only:

- the field table and the rules of the translation (README, VER-2);
- ANEMOS's layout (programmer's guide, "ANEMOS's layout");
- ANEMOS's control flow as the guide's ANEMOS sentences state it ([TOP-ISA-3],
  [TOP-ISA-4]: a JUMP fetch takes a command, [TOP-ISA-12]: `NOP n` lasts n
  commands at one command per cycle, [TOP-ISA-5]: EXIT sets only the PC);
- ANEMOS's read and write cycles (theory of operation, "ANEMOS's timing,
  compared"), from which the timing exclusions are computed, as #147 asked.

    tr = translate(kernel, rng)          # always returns; tr.reasons is empty if translated
    tr.ok, tr.words, tr.reasons
    report = Exclusions(); report.add_translation(tr); print(report.text())

A kernel is never dropped silently: `translate` either translates it or
lists every reason it can't, each with its spec rule, and `Exclusions`
counts them. The command streams for both sides are built from a
Translation by anemos_stream.py; anemos_runner.py runs ANEMOS.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field

import asm
import isa

CRF_ENTRIES = asm.CRF_ENTRIES
LANES = isa.RAW["lanes"]

# --- ANEMOS's layout (programmer's guide, "ANEMOS's layout") ------------------
# (msb, lsb). The control format is bankside's; R (data format) and A (ALU
# format) share bit 15; the three index fields are 5 bits.
A_FIELDS = {
    "opcode": (31, 28), "dst": (27, 25), "src0": (24, 22), "src1": (21, 19),
    "src2": (18, 16), "bit15": (15, 15), "dst_idx": (14, 10), "src0_idx": (9, 5),
    "src1_idx": (4, 0), "imm0": (18, 11), "imm1": (10, 0),
}
INDEX_MAX = 7                    # bankside's 3-bit index fields
ANEMOS_ROW_BITS = 13             # PIM-command row bits of ANEMOS's address (row MSB = host mode)
COL_BITS = 5                     # interfaces.md, COL_W
MAX_RUN = 4096                   # commands a kernel's run may take before it is excluded


def a_get(word: int, name: str) -> int:
    msb, lsb = A_FIELDS[name]
    return (word >> lsb) & ((1 << (msb - lsb + 1)) - 1)


# --- reasons --------------------------------------------------------------------
# key: (rule, what). The rule is the spec ID the VER-2 table names for the
# row; [bankside] where the row is DV's own.
REASONS = {
    "index>7":          ("guide, ANEMOS's layout", "an index value above 7"),
    "aam":              ("TOP-ISA-2", "A = 1 (AAM; non-AAM kernels only)"),
    "reserved-code":    ("TOP-ISA-2", "a reserved opcode or operand code"),
    "illegal":          ("TOP-ISA-2", "an illegal operand combination"),
    "mad-src2":         ("TOP-ISA-23", "a MAD whose SRC2 isn't SRF_A"),
    "jump-range":       ("TOP-ISA-26", "a JUMP whose IMM0 is 0 or above its PC"),
    "jump-imm1-0":      ("TOP-ISA-13", "a JUMP with IMM1 = 0"),
    "nop0":             ("TOP-ISA-12", "NOP 0 (1 slot against 256)"),
    "isa-6":            ("TOP-ISA-6", "a JUMP inside another loop's body"),
    "isa-7":            ("TOP-ISA-7", "a JUMP at a JUMP's target or right after a JUMP"),
    "mad-bank-grfb":    ("TOP-ISA-19", "a MAD with a bank src0 and src1 = GRF_B (ANEMOS bug, D15)"),
    "fill":             ("TOP-ISA-16", "FILL (not implemented in ANEMOS)"),
    "too-long":         ("TOP-ISA-14", "more than the CRF's 32 entries (after NOP insertion)"),
    "no-exit":          ("TOP-ISA-5", "the run doesn't reach EXIT"),
    "exit-loop-active": ("TOP-ISA-5", "the run reaches EXIT with loop_active = 1"),
    "unwritten-read":   ("TOP-ARCH-5", "a read of an entry nothing wrote"),
    "grfb-port":        ("TOP-ARCH-10", "GRF_B read port shared with a MAC's accumulator read"),
    "shared-port":      ("TOP-ARCH-10", "a read port shared with an earlier instruction's late read"),
    "write-merge":      ("TOP-PIPE-1", "two writes to one register file in one ANEMOS cycle"),
    "write-order":      ("TOP-PIPE-1", "a younger write to an entry lands before an older one's"),
    "early-read":       ("TOP-HAZ-1", "a read in or before the cycle an older write to the entry lands"),
    "late-read":        ("TOP-HAZ-1", "a read after a younger write to the entry has landed"),
    "bank-raw":         ("TOP-HAZ-6", "a column read fewer than 4 ANEMOS commands after a store to it"),
    "nan-timeout":      ("TOP-FP-6", "ANEMOS doesn't finish: a NaN into MUL or MAD, read from an SRF, or in SRF_M[0]"),
}


@dataclass(frozen=True)
class Reason:
    key: str
    pc: int | None = None          # ANEMOS PC (the kernel's own word index)
    detail: str = ""

    @property
    def rule(self) -> str:
        return REASONS[self.key][0]

    def __str__(self):
        where = f" at PC {self.pc}" if self.pc is not None else ""
        return f"{self.key} ({self.rule}){where}: {self.detail or REASONS[self.key][1]}"


class KernelError(ValueError):
    """The kernel itself is malformed (wrong address count, row out of
    range): a bug in the caller, not an exclusion."""


# --- the kernel -------------------------------------------------------------------
@dataclass
class Kernel:
    """An ANEMOS kernel (unit testplan, "A kernel"): its name, its words in
    ANEMOS's layout, the data the host loads, and one (row, column) per
    command ANEMOS executes other than a JUMP fetch, in execution order (a
    `NOP n` has n). `regs` maps (file, index) to 16 lanes (GRF_A, GRF_B) or
    one 16-bit value (SRF_M, SRF_A). `bank` maps (bank, row, column) to 16
    lanes, bank 0 = EVEN_BANK, 1 = ODD_BANK; a column the kernel reads and
    doesn't give is filled from the seed. `addresses` None: drawn from the
    seed."""
    name: str
    words: list[int]
    regs: dict = field(default_factory=dict)
    bank: dict = field(default_factory=dict)
    addresses: list | None = None


def from_text(name: str, text: str, **kw) -> Kernel:
    """A kernel written in the guide's assembler syntax, one instruction per
    line, encoded in ANEMOS's layout by the probes' encoder (probe_lib.word,
    checked against ANEMOS's headers by every probe run)."""
    import sys
    from pathlib import Path
    probes = Path(__file__).resolve().parents[1] / "anemos" / "probes"
    if str(probes) not in sys.path:
        sys.path.insert(0, str(probes))
    import probe_lib
    lines = [l.split(";")[0].strip() for l in text.splitlines()]
    return Kernel(name, [probe_lib.word(l) for l in lines if l], **kw)


# --- one word ------------------------------------------------------------------------
def translate_word(aw: int, imm0: int | None = None) -> tuple[int, list[Reason]]:
    """One ANEMOS word rewritten field by field into a bankside word,
    starting from all zeros (README, VER-2, the field table). Returns the
    word and the reasons, found in this word alone, why it can't be
    translated (the word is still built, with an index above 7 written as
    its low 3 bits, so it can be shown). `imm0`: JUMP's recomputed IMM0."""
    reasons = []
    op = a_get(aw, "opcode")
    name = isa.OPCODE_NAMES.get(op)
    if name is None:
        return isa.put(0, "control", "opcode", op), [Reason("reserved-code", detail=f"reserved opcode {op}")]
    ins = isa.INSTRS[name]
    fmt = ins.format
    w = isa.put(0, fmt, "opcode", op)
    if fmt == "control":
        if name == "NOP":
            w = isa.put(w, fmt, "imm0", a_get(aw, "imm0"))          # IMM1 written as 0 ([TOP-ISA-25])
            if a_get(aw, "imm0") == 0:
                reasons.append(Reason("nop0"))
        elif name == "JUMP":
            w = isa.put(w, fmt, "imm0", a_get(aw, "imm0") if imm0 is None else imm0)
            w = isa.put(w, fmt, "imm1", a_get(aw, "imm1"))
        return w, reasons                                           # EXIT: IMM0, IMM1 written as 0

    codes = {f: a_get(aw, f) for f in ins.operand_fields if f != "src2"}
    for f, c in codes.items():
        w = isa.put(w, fmt, f, c)
    names = {f: isa.OPERAND_NAMES.get(c) for f, c in codes.items()}

    def index(f):
        """An index field: 0 for a bank operand ([TOP-ISA-9]), except MAD's
        SRC1#, the SRF_A addend's index ([TOP-ISA-20]); copied if <= 7."""
        v = a_get(aw, f + "_idx")
        bank = isa.is_bank(names.get(f) or "")
        if bank and not (name == "MAD" and f == "src1"):
            return 0
        if v > INDEX_MAX:
            reasons.append(Reason("index>7", detail=f"{f.upper()}# = {v}"))
        return v & INDEX_MAX

    w = isa.put(w, fmt, "dst_idx", index("dst"))
    w = isa.put(w, fmt, "src0_idx", index("src0"))
    if fmt == "data":
        w = isa.put(w, fmt, "relu", a_get(aw, "bit15"))   # R moved 15 -> 12; SRC1# not written
        if name == "FILL":
            reasons.append(Reason("fill"))
    else:
        w = isa.put(w, fmt, "src1_idx", index("src1"))
        if name == "MAD":
            w = isa.put(w, fmt, "src2", a_get(aw, "src2"))
        elif name == "MAC":
            w = isa.put(w, fmt, "src2", isa.OPERANDS["GRF_B"])   # as the assembler writes it ([TOP-ISA-1])
        w = isa.put(w, fmt, "aam", a_get(aw, "bit15"))
    legal, rule, why = isa.legality(w)
    if not legal:
        key = {"TOP-ISA-23": "mad-src2"}.get(rule)
        if key is None:
            key = "aam" if "A = 1" in why else "reserved-code" if "reserved" in why else "illegal"
        reasons.append(Reason(key, detail=why))
    return w, reasons


# --- operands and ANEMOS's timing ------------------------------------------------------
FAMILY = {"GRF_A": "GRF_A", "GRF_B": "GRF_B", "SRF_M": "SRF", "SRF_A": "SRF"}   # ANEMOS: one SRF port


@dataclass
class Access:
    """What one legal word does, for the analyses: register reads (with the
    role), the register write, the bank read and the bank store."""
    reads: list              # (file, index, role): role src0, src1, addend, acc
    write: tuple | None      # (file, index)
    bank_read: int | None    # 0 even, 1 odd
    bank_store: int | None
    has_bank: bool


def access(word: int) -> Access:
    d = isa.decode(word)
    if d.name is None or d.format == "control":
        return Access([], None, None, None, False)
    f = d.fields

    def ent(fld):
        n = d.ops[fld]
        return None if isa.is_bank(n) else (n, f[fld + "_idx"])

    srcs = ["src0"] + (["src1"] if "src1" in d.ops else [])
    reads = [(*ent(s), s) for s in srcs if ent(s)]
    bank_src = [d.ops[s] for s in srcs if isa.is_bank(d.ops[s])]
    bank_read = (isa.BANKS.index(bank_src[0])) if bank_src else None
    if d.name == "MAD":
        reads.append(("SRF_A", f["src1_idx"], "addend"))
    if d.name == "MAC":
        reads.append(("GRF_B", f["dst_idx"], "acc"))
    dst = d.ops["dst"]
    store = isa.BANKS.index(dst) if isa.is_bank(dst) else None
    write = None if store is not None else (dst, f["dst_idx"])
    return Access(reads, write, bank_read, store, bank_read is not None)


def anemos_timing(word: int):
    """ANEMOS's read and write cycles for one legal word, counted from its
    own command (theory of operation, "ANEMOS's timing, compared", the
    table): returns ([(cycle, file, index, role)], (cycle, file, index) or
    None). The cycle of a write is the one in which it lands: a read in
    that cycle still sees the old value (no write-through, D21)."""
    d = isa.decode(word)
    a = access(word)
    if d.name is None or d.format == "control":
        return [], None
    if d.name in ("MOV", "FILL"):
        if a.has_bank:                              # bank load: written at 1
            return [], (1, *a.write)
        reads = [(0, *a.reads[0])]                  # MOV from a register, bank store: 0
        return reads, (None if a.write is None else (0, *a.write))
    base = 1 if a.has_bank else 0                   # sources read at 0, or 1 with a bank operand
    reads = [(base + (1 if role in ("addend", "acc") else 0), fl, ix, role) for fl, ix, role in a.reads]
    lat = base + (2 if d.name in ("MAD", "MAC") else 1)
    return reads, (lat, *a.write)


# --- control flow ------------------------------------------------------------------------
@dataclass
class Step:
    """One command (ANEMOS) or slot (bankside) of a run."""
    n: int                   # command or slot number, from 0
    pc: int                  # the PC fetched (for a NOP's wait: the NOP's)
    kind: str                # "exec", "wait" (a NOP's later slots), "jump" (ANEMOS's JUMP fetch)
    occ: int | None = None   # occurrence number of an executed word, in execution order


def run_steps(words: list[int], jump_cost: int):
    """The control flow of one run from PC 0 to EXIT, as both sides share
    it ([TOP-ISA-3] loop state, [TOP-ISA-8] wrap, [TOP-ISA-12] NOP n = n
    slots or commands), with a JUMP fetch taking `jump_cost` commands (ANEMOS
    1, bankside 0, [TOP-ISA-4]). For legal programs that keep [TOP-ISA-6],
    [TOP-ISA-7], have no NOP 0 and no IMM1 = 0. Returns (steps, loop_active
    at EXIT) or (steps, None) if EXIT isn't reached within MAX_RUN."""
    n = len(words)
    dec = [isa.decode(w) for w in words]
    pc, active, cnt = 0, False, 0
    steps, occ, guard = [], 0, 0
    while len(steps) < MAX_RUN and guard < 4 * MAX_RUN:
        guard += 1
        if pc >= n:
            return steps, None                      # ran off the end of a short program
        d = dec[pc]
        if d.name == "JUMP":
            for _ in range(jump_cost):
                steps.append(Step(len(steps), pc, "jump"))
            imm0, imm1 = d.fields["imm0"], d.fields["imm1"]
            if not active:
                active, cnt, pc = True, imm1 - 1, pc - imm0
            elif cnt:
                cnt, pc = cnt - 1, pc - imm0
            else:
                active, pc = False, (pc + 1) % CRF_ENTRIES if n == CRF_ENTRIES else pc + 1
            continue
        steps.append(Step(len(steps), pc, "exec", occ))
        occ += 1
        if d.name == "NOP":
            for _ in range(d.fields["imm0"] - 1):
                steps.append(Step(len(steps), pc, "wait"))
        if d.name == "EXIT":
            return steps, active
        pc = (pc + 1) % CRF_ENTRIES if n == CRF_ENTRIES else pc + 1
    return steps, None


# --- the translation ---------------------------------------------------------------------------
@dataclass
class Translation:
    kernel: Kernel
    reasons: list                       # empty: translated
    words: list | None = None           # bankside words, NOPs inserted, JUMPs recomputed
    orig: list | None = None            # orig[pc] = the kernel's PC of bankside word pc, None = inserted NOP
    pads: list | None = None            # pads[i] = NOP slots inserted in front of kernel word i
    anemos: list | None = None          # ANEMOS's steps (commands), JUMP fetches included
    bankside: list | None = None        # bankside's steps (slots)
    addresses: list | None = None       # (row, col) per ANEMOS non-JUMP command
    nop_addresses: list | None = None   # (row, col) per inserted-NOP slot, in run order
    bank_init: dict | None = None       # (bank, row, col) -> lanes: the bank both sides start from
    base_words: list | None = None      # bankside words before NOP insertion

    @property
    def ok(self) -> bool:
        return not self.reasons

    @property
    def name(self) -> str:
        return self.kernel.name


def _random_lanes(rng) -> list[int]:
    """16 finite FP16 values of modest size (exponent 13 to 17: 0.125 to
    under 8): no NaN, no infinity, no overflow in a few operations, so a
    filled column never makes ANEMOS stop on a NaN of its own."""
    return [(rng.getrandbits(1) << 15) | (rng.randint(13, 17) << 10) | rng.getrandbits(10)
            for _ in range(LANES)]


def _static(kernel: Kernel, base: list[int], per_word: list[list[Reason]]) -> list[Reason]:
    reasons = []
    for pc, rs in enumerate(per_word):
        reasons += [Reason(r.key, pc, r.detail) for r in rs]
    if len(base) > CRF_ENTRIES:
        reasons.append(Reason("too-long", detail=f"{len(base)} words"))
    for pc, w in enumerate(base[:CRF_ENTRIES]):
        d = isa.decode(w)
        if d.name == "JUMP":
            ok, rule, why = isa.legality(w, pc)
            if not ok:
                reasons.append(Reason("jump-range", pc, why))
            elif d.fields["imm1"] == 0:
                reasons.append(Reason("jump-imm1-0", pc))
        if d.name == "MAD" and isa.is_bank(d.ops.get("src0") or "") and d.ops.get("src1") == "GRF_B":
            reasons.append(Reason("mad-bank-grfb", pc))
    if not reasons:
        for f in asm.check_rules(base):
            if f.check in ("ISA-6", "ISA-7"):
                reasons.append(Reason(f.check.lower(), f.pc, f.message))
    return reasons


def _analyse_anemos(kernel: Kernel, base: list[int], steps: list[Step], addrs: list) -> list[Reason]:
    """The exclusions that depend on the run: unwritten reads, and the
    timing rows computed from ANEMOS's read and write cycles, at one
    command per cycle (cycle = command number)."""
    reasons = []
    execs = [s for s in steps if s.kind == "exec"]
    # [TOP-ARCH-5]: a read of an entry neither the host nor an earlier
    # instruction wrote (register files only; the bank is the kernel's).
    written = {(f, i) for f, i in kernel.regs}
    for s in execs:
        a = access(base[s.pc])
        for fl, ix, role in a.reads:
            if (fl, ix) not in written:
                reasons.append(Reason("unwritten-read", s.pc, f"{role} {fl}[{ix}] at command {s.n}"))
                written.add((fl, ix))
        if a.write:
            written.add(a.write)
    # ANEMOS's cycles: each read (cycle, family, file, index, occ, pc, role), each write.
    reads, writes = [], []
    for s in execs:
        rd, wr = anemos_timing(base[s.pc])
        for dc, fl, ix, role in rd:
            reads.append((s.n + dc, FAMILY[fl], fl, ix, s.occ, s.pc, role))
        if wr:
            writes.append((s.n + wr[0], FAMILY[wr[1]], wr[1], wr[2], s.occ, s.pc))
    seen = set()

    def add(key, pc, detail):
        if (key, pc, detail) not in seen:
            seen.add((key, pc, detail))
            reasons.append(Reason(key, pc, detail))

    # [TOP-ARCH-10]: two instructions reading one file (SRF_M and SRF_A one
    # file) in one cycle at different entries; the port isn't looked at (D26).
    by_cycle = {}
    for r in reads:
        by_cycle.setdefault((r[0], r[1]), []).append(r)
    for (cyc, fam), rs in sorted(by_cycle.items()):
        for i, a in enumerate(rs):
            for b in rs[i + 1:]:
                if a[4] != b[4] and (a[2], a[3]) != (b[2], b[3]):
                    key = "grfb-port" if "acc" in (a[6], b[6]) else "shared-port"
                    old, new = (a, b) if a[4] < b[4] else (b, a)
                    add(key, new[5], f"cycle {cyc}: {old[6]} {old[2]}[{old[3]}] of PC {old[5]} and "
                                     f"{new[6]} {new[2]}[{new[3]}] of PC {new[5]}")
    # [TOP-PIPE-1]: two writes to one file in one cycle; a younger write to an
    # entry landing before an older one's.
    for i, a in enumerate(writes):
        for b in writes[i + 1:]:
            old, new = (a, b) if a[4] < b[4] else (b, a)
            if a[0] == b[0] and a[1] == b[1]:
                add("write-merge", new[5], f"cycle {a[0]}: {old[2]}[{old[3]}] of PC {old[5]} and "
                                           f"{new[2]}[{new[3]}] of PC {new[5]}")
            elif (a[2], a[3]) == (b[2], b[3]) and new[0] < old[0]:
                add("write-order", new[5], f"{new[2]}[{new[3]}]: PC {new[5]} lands in cycle {new[0]}, "
                                           f"the older PC {old[5]} in cycle {old[0]}")
    # Reads against writes in ANEMOS's cycles ([TOP-HAZ-1], D21, [bankside]): a
    # read in or before the cycle an older write to its entry lands sees the
    # old value; a read after a younger write to its entry has landed sees
    # the new one. The translated kernel reads in program order.
    for r in reads:
        for w in writes:
            if (w[2], w[3]) != (r[2], r[3]) or w[4] == r[4]:
                continue
            if w[4] < r[4] and r[0] <= w[0]:
                add("early-read", r[5], f"{r[6]} {r[2]}[{r[3]}] read in cycle {r[0]}, PC {w[5]}'s write "
                                        f"lands in cycle {w[0]}")
            if w[4] > r[4] and w[0] < r[0]:
                add("late-read", r[5], f"{r[6]} {r[2]}[{r[3]}] read in cycle {r[0]}, the younger PC {w[5]}'s "
                                       f"write landed in cycle {w[0]}")
    # [TOP-HAZ-6]: a column read fewer than 4 ANEMOS commands after a store to it.
    addr_of = {}
    k = 0
    for s in steps:
        if s.kind != "jump":
            addr_of[s.n] = addrs[k]
            k += 1
    stores = []
    for s in execs:
        a = access(base[s.pc])
        if a.bank_read is not None:
            col = (a.bank_read, *addr_of[s.n])
            for c, sc, spc in stores:
                if sc == col and s.n - c < 4:
                    add("bank-raw", s.pc, f"bank {col} read at command {s.n}, stored at command {c} by PC {spc}")
        if a.bank_store is not None:
            stores.append((s.n, (a.bank_store, *addr_of[s.n]), s.pc))
    return reasons


def _build(base: list[int], pads: list[int]):
    """The bankside program: NOP pads[i] in front of word i, each JUMP's IMM0
    recomputed so that it lands on the same kernel word, at the first NOP
    inserted in front of it if any (so its pad is on both paths)."""
    words, orig, start, pos = [], [], [], []
    for i, w in enumerate(base):
        start.append(len(words))
        if pads[i]:
            words.append(isa.put(isa.put(0, "control", "opcode", isa.OPCODES["NOP"]), "control", "imm0", pads[i]))
            orig.append(None)
        pos.append(len(words))
        words.append(w)
        orig.append(i)
    for i, w in enumerate(base):
        d = isa.decode(w)
        if d.name == "JUMP":
            t = i - d.fields["imm0"]
            words[pos[i]] = isa.put(w, "control", "imm0", pos[i] - start[t])
    return words, orig


def bankside_violation(words: list[int], orig: list, addrs: list):
    """The first break of [TOP-HAZ-3] or [TOP-HAZ-6] along bankside's run of
    `words`, in slots: (kernel PC of the reader, slots short, rule, detail),
    or None. `addrs`: (row, col) per ANEMOS non-JUMP command, which are, in
    order, the slots of the kernel's own words."""
    steps, _ = run_steps(words, 0)
    last, stores, k = {}, [], 0
    for s in steps:
        if orig[s.pc] is None:
            continue                                  # an inserted NOP's slot
        addr = addrs[k]
        k += 1
        if s.kind != "exec":
            continue
        a = access(words[s.pc])
        # S2 reads only: the MAC accumulator has no rule ([TOP-HAZ-4]).
        for fl, ix, role in a.reads:
            if role != "acc" and (fl, ix) in last and s.n - last[(fl, ix)][0] < 3:
                ps, pp = last[(fl, ix)]
                return orig[s.pc], 3 - (s.n - ps), "TOP-HAZ-3", f"{fl}[{ix}] {s.n - ps} slot(s) after PC {pp}"
        if a.bank_read is not None:
            col = (a.bank_read, *addr)
            for c, sc, sp in reversed(stores):
                if sc == col and s.n - c < 4:
                    return orig[s.pc], 4 - (s.n - c), "TOP-HAZ-6", f"bank {col} {s.n - c} slot(s) after PC {sp}"
        if a.write:
            last[a.write] = (s.n, orig[s.pc])
        if a.bank_store is not None:
            stores.append((s.n, (a.bank_store, *addr), orig[s.pc]))
    return None


def insert_nops(base: list[int], addrs: list):
    """NOPs wherever [TOP-HAZ-3] or [TOP-HAZ-6] needs them: repeatedly, the
    first break along bankside's run gets the slots it is short, in front of
    its reader. A later pad can make an earlier one too long (a pad on a
    loop's back edge also lengthens the first pass), so each pad is then cut
    back while the program still keeps both rules: every inserted slot is
    needed. Returns (words, orig, pads)."""
    pads = [0] * len(base)
    for _ in range(100 * len(base) + 100):
        words, orig = _build(base, pads)
        v = bankside_violation(words, orig, addrs)
        if v is None:
            break
        pads[v[0]] += v[1]
    else:
        raise RuntimeError("NOP insertion didn't converge")
    for i in range(len(pads)):
        while pads[i]:
            pads[i] -= 1
            words, orig = _build(base, pads)
            if bankside_violation(words, orig, addrs) is not None:
                pads[i] += 1
                break
    words, orig = _build(base, pads)
    return words, orig, pads


def translate(kernel: Kernel, rng: random.Random | None = None) -> Translation:
    """Translates `kernel` (README, VER-2). Always returns a Translation:
    with reasons (not translated, every reason found listed) or with the
    bankside words, both runs, the addresses and the bank both start from.
    `rng` draws what the kernel leaves open: addresses, the inserted NOP
    slots' addresses, bank columns read but not given."""
    rng = rng or random.Random(0)
    per_word, base = [], []
    for aw in kernel.words:
        w, rs = translate_word(aw)
        base.append(w)
        per_word.append(rs)
    reasons = _static(kernel, base, per_word)
    tr = Translation(kernel, reasons, base_words=base)
    if reasons:
        return tr
    steps, active = run_steps(base, 1)
    if active is None:
        tr.reasons.append(Reason("no-exit", detail=f"no EXIT within {len(steps)} commands"))
        return tr
    n_addr = sum(s.kind != "jump" for s in steps)
    if kernel.addresses is None:
        addrs = [(rng.randrange(1 << ANEMOS_ROW_BITS), rng.randrange(1 << COL_BITS)) for _ in range(n_addr)]
    else:
        addrs = [tuple(a) for a in kernel.addresses]
        if len(addrs) != n_addr:
            raise KernelError(f"{kernel.name}: {len(addrs)} addresses for {n_addr} non-JUMP commands")
    for r, c in addrs:
        if not (0 <= r < (1 << ANEMOS_ROW_BITS) and 0 <= c < (1 << COL_BITS)):
            raise KernelError(f"{kernel.name}: address ({r}, {c}) out of range "
                              f"(row < 2**{ANEMOS_ROW_BITS}, column < 2**{COL_BITS})")
    tr.anemos, tr.addresses = steps, addrs
    if active:
        tr.reasons.append(Reason("exit-loop-active"))
    tr.reasons += _analyse_anemos(kernel, base, steps, addrs)
    if tr.reasons:
        return tr
    words, orig, pads = insert_nops(base, addrs)
    tr.pads = pads
    if len(words) > CRF_ENTRIES:
        tr.reasons.append(Reason("too-long", detail=f"{len(words)} words after inserting {sum(p > 0 for p in pads)} NOPs"))
        return tr
    tr.words, tr.orig = words, orig
    tr.bankside, _ = run_steps(words, 0)
    tr.nop_addresses = [(rng.randrange(1 << ANEMOS_ROW_BITS), rng.randrange(1 << COL_BITS))
                        for s in tr.bankside if orig[s.pc] is None]
    # The bank both sides start from: the kernel's columns, and every other
    # column the run reads, from the seed.
    bank = {tuple(k): list(v) for k, v in kernel.bank.items()}
    k = 0
    for s in steps:
        if s.kind == "jump":
            continue
        a = access(base[s.pc]) if s.kind == "exec" else None
        if a and a.bank_read is not None:
            col = (a.bank_read, *addrs[k])
            if col not in bank:
                bank[col] = _random_lanes(rng)
        k += 1
    tr.bank_init = bank
    return tr


# --- the exclusions report ------------------------------------------------------------------
class Exclusions:
    """Every kernel given, translated or excluded by name with its reasons,
    and the counts per reason. The runner and the comparison (#119) add the
    run-time exclusions (`add`, e.g. nan-timeout) to the same report."""

    def __init__(self):
        self.kernels = {}          # name -> list of Reason (empty: translated and kept)

    def add_translation(self, tr: Translation):
        if tr.name in self.kernels:
            raise ValueError(f"kernel name {tr.name!r} given twice")
        self.kernels[tr.name] = list(tr.reasons)

    def add(self, name: str, reason: Reason):
        self.kernels.setdefault(name, []).append(reason)

    @property
    def kept(self) -> list:
        return [n for n, rs in self.kernels.items() if not rs]

    @property
    def excluded(self) -> list:
        return [n for n, rs in self.kernels.items() if rs]

    def counts(self) -> Counter:
        """Kernels per reason (a kernel counts once per reason it has)."""
        c = Counter()
        for rs in self.kernels.values():
            for k in {r.key for r in rs}:
                c[k] += 1
        return c

    def text(self) -> str:
        lines = [f"VER-2 kernels: {len(self.kernels)} given, {len(self.kept)} kept, "
                 f"{len(self.excluded)} excluded"]
        c = self.counts()
        if c:
            lines.append("excluded, by reason (a kernel counts once per reason):")
            for key in REASONS:
                if c[key]:
                    lines.append(f"  {c[key]:5d}  {key:17s} [{REASONS[key][0]}] {REASONS[key][1]}")
        for name in self.excluded:
            lines.append(f"  {name}:")
            for r in self.kernels[name]:
                lines.append(f"      {r}")
        return "\n".join(lines)
