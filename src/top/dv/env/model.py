"""The bankside reference model: Model, CycleIn, CycleOut, Report. Owner: DV.

The interface is the unit testplan's "The reference model's interface"
(src/top/dv/unit_testplan.md): one call of `step` per clock cycle, taking
every input of interfaces.md for that cycle and returning what the unit
drives during it, then applying the rising edge at its end ([TOP-ARCH-11]),
reset last of all ([TOP-IF-4]).

    model = Model()                       # no defined state until the first reset ([TOP-IF-13])
    out = model.step(CycleIn(rst_n=0))    # the first reset cycle
    out = model.step(CycleIn(trig_valid=1, trig_row=3, trig_col=5, ...))

Two modes under one interface:

- `Model()` (`inorder=False`), the reference model, cycle level (#115). The
  five stages of the theory of operation's Pipeline: S1 in the trigger's
  cycle (model_core.plan_slot: fetch, JUMP, bank request), then one stage
  per cycle, S2 (read_sources: register sources and bank data), S3
  (mult_stage), S4 (add_stage; MAC's accumulator), S5 (result_write: the
  register-file write or `bank_wr`). Every slot is an entry
  ([TOP-PIPE-4]); every write is in S5, 4 cycles after the slot
  ([TOP-PIPE-1]). Reads are write-through ([TOP-HAZ-1], [TOP-HAZ-2]), so a
  read in cycle t sees exactly the writes whose S5 cycle is t or earlier,
  which is [TOP-HAZ-5] when a rule is broken. A reset cycle lets its S5
  entry write and removes every other entry ([TOP-IF-4]).
- `Model(inorder=True)`, #114's stand-in: every slot runs its whole
  datapath in the cycle after its trigger, so each slot sees the results
  of every earlier one. The cycle level is checked against it on programs
  that keep the rules (`test_random_inorder`).

Reports, in the cycle of the violating slot or write, after which the
model applies the rule's defined outcome and goes on predicting:

- "unwritten-read" ([TOP-ARCH-5]): a program read of an entry whose
  written flag is clear; `predicting` is False from then on.
- "rule-break", the programming rules of the guide's "Programming rules":
  [TOP-HAZ-3] and [TOP-HAZ-6] (cycle level only; slots counted since the
  last reset, theory of operation "Counting slots across a reset", #125);
  the run-time checks of [TOP-ISA-6] and [TOP-ISA-7] ("JUMP rules: the
  text and the run", #145); [TOP-ISA-14] (a JUMP outside it, which runs as
  [TOP-ISA-26]'s one-slot NOP); [TOP-IF-6] (a configuration write while
  `busy` = 1 or `trig_valid` = 1, ignored by [TOP-IF-8]); and [TOP-IF-13]
  (a trigger or a configuration write before the first reset has ended).

`CycleOut.operand_reads` lists the operand values read in the cycle (S2
sources and MAC's S4 accumulator), for checks that need operands, such as
#119's NaN check.

Lane masks (#119), `Model(masks=True)`: every register-file entry carries
a mark (16 bits for a GRF, one for an SRF), set and carried by masks.py
as the system testplan's masks paragraph says; `rf_write.mask` and
`bank_wr.mask` carry them out, and the bank's marks come back in through
`step(cin, bank_rd_mask=...)` (the harness passes the v1 bank's). The
marks are the comparison's, not the unit's: they have no RTL port, and
nothing in them changes a value. Off (the default), every mark is 0 and
nothing is computed.
"""
from dataclasses import dataclass, field

import fp16_lane as fp
import masks as mk
import model_core as mc


@dataclass
class CycleIn:
    """Every input of interfaces.md, for one cycle."""
    rst_n: int = 1
    trig_valid: int = 0
    trig_row: int = 0
    trig_col: int = 0
    bank_rd_data: int | None = None    # what the bank drives this cycle (None: nothing)
    cfg_wr_en: int = 0
    cfg_wr_sel: int = 0
    cfg_wr_idx: int = 0
    cfg_wr_data: int = 0
    dbg_rd_sel: int = 0
    dbg_rd_idx: int = 0


@dataclass(frozen=True)
class BankRead:
    sel: int                  # 0 EVEN_BANK, 1 ODD_BANK
    row: int
    col: int


@dataclass(frozen=True)
class BankWrite:
    sel: int
    row: int
    col: int
    data: int                 # 256 bits
    mask: int = 0             # lane marks (#119): bit l for lane l; 0 while masks are off


@dataclass(frozen=True)
class RfWrite:
    file: str                 # GRF_A, GRF_B, SRF_M, SRF_A, CRF
    idx: int
    data: int
    source: str               # "S5" (a program's write) or "cfg" (the configuration port)
    mask: int = 0             # lane marks (#119): 16 bits for a GRF, 0 or 1 for an SRF


@dataclass(frozen=True)
class Slot:
    """What a slot issued (a trace for tests and review pages)."""
    cycle: int
    kind: str                 # model_core's kinds: NOPSLOT ILLJ HOLD ILL NOP EXIT OP
    pc: int | None
    word: int | None
    jump_pc: int | None       # the JUMP resolved in the slot, if any
    hold_pc: int | None       # HOLD: the JUMP held over to the next slot
    pc_after: int             # the control state after the slot
    loop_active: int
    loop_cnt: int
    nop_cnt: int
    row: int = 0              # the slot's trigger address ([TOP-ARCH-6])
    col: int = 0


@dataclass(frozen=True)
class OperandRead:
    """Operand values an instruction read in one cycle. `stage` "S2": the
    sources, in model_core.Op.srcs order (src0, src1, MAD's SRF_A addend),
    a 256-bit int for a GRF entry or the bank column, a 16-bit int for an
    SRF entry; "S4": MAC's accumulator, one 256-bit value. None for an entry
    never written ([TOP-ARCH-9]: its value isn't known)."""
    cycle: int
    slot_cycle: int
    pc: int
    word: int
    op: str                   # the instruction, as model_core.Op prints it
    stage: str                # "S2" or "S4"
    operands: tuple           # model_core.Operand per value: GRF_A[1], EVEN_BANK, ...
    values: tuple
    marks: tuple = ()         # with masks on: each value's lane marks (#119)


@dataclass(frozen=True)
class Report:
    cycle: int
    pc: int | None
    kind: str                 # "unwritten-read" or "rule-break"
    rule: str                 # "TOP-ARCH-5", "TOP-HAZ-3", ...
    detail: str


@dataclass
class CycleOut:
    """What the unit drives during the cycle. None: not predicted."""
    defined: bool                       # False up to and including the first reset cycle
    busy: int | None = None             # [TOP-IF-7]
    err_illegal: int | None = None      # [TOP-ISA-24]
    bank_rd: BankRead | None = None     # bank_rd_en = 1 ([TOP-IF-2])
    bank_wr: BankWrite | None = None    # bank_wr_en = 1 ([TOP-IF-3])
    rf_write: RfWrite | None = None     # the write that takes effect at the end of the cycle
    dbg_rd_data: int | None = None      # [TOP-IF-11], [TOP-IF-12]
    slot: Slot | None = None
    reports: list = field(default_factory=list)
    predicting: bool = True             # False from an unwritten read on ([TOP-ARCH-9])
    operand_reads: list = field(default_factory=list)
    in_flight: tuple = ()               # (stage, slot PC) of the entries in S2 to S5 (trace only)


@dataclass
class _Entry:
    """A pipeline entry ([TOP-PIPE-4]): the slot and what its stages have
    computed so far. `plan.op` is None for a slot that writes nothing."""
    slot_cycle: int
    plan: mc.SlotPlan
    row: int
    col: int
    vals: list | None = None              # after S2
    marks: tuple = ()                     # after S2, with masks on: each source's mark
    rmask: int = 0                        # after S4, with masks on: the result's mark
    prod: object = None                   # after S3
    result: mc.Result | None = None       # after S4, written in S5


@dataclass(frozen=True)
class _Hist:
    """One slot since the last reset, for [TOP-HAZ-3] and [TOP-HAZ-6]."""
    cycle: int
    pc: int | None
    reg: tuple | None                     # (file, idx) its S5 writes
    bank: tuple | None                    # (sel, row, col) it stores to


class _WriteThrough:
    """The register files as a read port sees them in a cycle: the entry the
    write port writes in that cycle reads as the value being written
    ([TOP-HAZ-1], [TOP-HAZ-2])."""

    def __init__(self, rf, wr, marks=None):
        self.rf, self.wr, self.marks = rf, wr, marks

    def get(self, f, i):
        if self.wr is not None and self.wr.file == f and self.wr.idx == i:
            return self.wr.data
        return self.rf.get(f, i)

    def mark(self, f, i):
        """The entry's lane marks, write-through like its value (#119)."""
        if self.wr is not None and self.wr.file == f and self.wr.idx == i:
            return self.wr.mask
        return self.marks.get((f, i), 0)


# [TOP-HAZ-3]: no source read of an entry written fewer than 3 slots
# earlier; [TOP-HAZ-6]: no bank read of a column stored fewer than 4 slots
# earlier.
HAZ3_SLOTS = 3
HAZ6_SLOTS = 4


class Model:
    def __init__(self, inorder=False, masks=False):
        self.inorder = inorder
        self.masks = masks
        self.marks = {}               # (file, idx) -> lane marks (#119); absent: 0
        self._bank_mark = 0           # the marks of this cycle's bank_rd_data
        self.cycle = 0
        self.started = False          # True from the edge ending the first reset cycle
        self.rf = mc.RegFiles()
        self.ctl = mc.Control()
        self.predicting = True
        self.reports = []
        # in-order mode
        self.pending = None           # _Entry issued last cycle, runs this cycle
        self.issued = []              # cycles of the slots issued since the last reset ([TOP-IF-7])
        # cycle level
        self.pipe = [None] * 4        # the entries in S2, S3, S4, S5 during the cycle
        self.hist = []                # the last slots since the last reset (_Hist)

    # -------------------------------------------------------------- helpers

    def _busy(self):
        """[TOP-IF-7], from state held during the cycle: an entry in S2 to
        S5 (none survives a reset edge), NOP slots left, or loop_active."""
        if self.inorder:
            t = self.cycle
            entry = any(t - 4 <= c <= t - 1 for c in self.issued)
        else:
            entry = any(e is not None for e in self.pipe)
        return int(entry or self.ctl.nop_cnt != 0 or self.ctl.loop_active == 1)

    def _report(self, out, pc, kind, rule, detail):
        r = Report(self.cycle, pc, kind, rule, detail)
        out.reports.append(r)
        self.reports.append(r)
        if kind == "unwritten-read":
            self.predicting = False

    def _crf(self, out, pc_for_report):
        def get(i):
            w = self.rf.get("CRF", i)
            if w is None:
                self._report(out, pc_for_report, "unwritten-read", "TOP-ARCH-5",
                             f"fetch of CRF[{i}], never written")
            return w
        return get

    @staticmethod
    def _cfg_target(cin):
        """[TOP-IF-9], [TOP-IF-10] conditions 2 and 3: (file, idx) or None."""
        f = mc.SEL_CODES.get(cin.cfg_wr_sel)
        if f is None or not 0 <= cin.cfg_wr_idx < mc.FILE_SHAPE[f][0]:
            return None
        return f, cin.cfg_wr_idx

    # -------------------------------------------------------------- one cycle

    def step(self, cin, bank_rd_mask=0):
        """One cycle. `bank_rd_mask`: the lane marks of `cin.bank_rd_data`
        (#119; used only with masks on, and no RTL port)."""
        if not self.started:
            return self._step_before_reset(cin)
        out = CycleOut(defined=True, busy=self._busy(), err_illegal=self.ctl.err_illegal)
        self._bank_mark = bank_rd_mask if self.masks else 0
        if self.inorder:
            self._datapath_inorder(out, cin)
        else:
            self._datapath_pipeline(out, cin)
        entry = self._s1(out, cin)
        self._cfg(out, cin)
        out.dbg_rd_data = self._dbg(cin, out.rf_write)
        out.predicting = self.predicting

        # The edge at the end of the cycle.
        if out.rf_write is not None:
            self.rf.set(out.rf_write.file, out.rf_write.idx, out.rf_write.data)
            if self.masks:
                self.marks[(out.rf_write.file, out.rf_write.idx)] = out.rf_write.mask
        if entry is not None:
            self.ctl.apply(entry.plan)
            self.issued = (self.issued + [self.cycle])[-4:]
        if self.inorder:
            self.pending = entry if entry is not None and entry.plan.op is not None else None
        else:
            self.pipe = [entry] + self.pipe[:3]
        if not cin.rst_n:                       # reset last ([TOP-IF-4])
            self._reset_edge()
        self.cycle += 1
        return out

    # S1 --------------------------------------------------------------------

    def _s1(self, out, cin):
        """S1: a slot ([TOP-IF-1]): the fetch and the JUMP (plan_slot), the
        bank request ([TOP-IF-2]) and the run-time rule checks, all in the
        trigger's cycle. Returns the new entry, or None."""
        if not (cin.trig_valid and cin.rst_n):
            return None
        plan = mc.plan_slot(self.ctl, self._crf(out, self.ctl.pc))
        row, col = cin.trig_row, cin.trig_col
        out.slot = Slot(self.cycle, plan.kind, plan.pc, plan.word, plan.jump_pc, plan.hold_pc,
                        plan.next["pc"], plan.next["loop_active"], plan.next["loop_cnt"],
                        plan.next["nop_cnt"], row, col)
        op = plan.op
        if op is not None and op.bank_read is not None:
            out.bank_rd = BankRead(op.bank_read, row, col)
        self._jump_rules(out, plan)
        if not self.inorder:
            self._hazard_rules(out, plan, row, col)
        return _Entry(self.cycle, plan, row, col)

    def _jump_rules(self, out, plan):
        """The run-time checks of the guide's "JUMP rules: the text and the
        run", and [TOP-ISA-14]."""
        if (plan.jump_pc is not None and plan.jump_from_active == 1
                and plan.jump_pc != self.ctl.loop_set_pc):
            self._report(out, plan.jump_pc, "rule-break", "TOP-ISA-6",
                         f"JUMP at PC {plan.jump_pc} resolved inside the loop set by the JUMP at "
                         f"PC {self.ctl.loop_set_pc}")
        if plan.kind == mc.HOLD:
            self._report(out, plan.jump_pc, "rule-break", "TOP-ISA-7",
                         f"the JUMP at PC {plan.jump_pc} leads to the JUMP at PC {plan.hold_pc}: "
                         "NOP 1 ([TOP-ISA-27])")
        if plan.kind == mc.ILLJ:
            self._report(out, plan.pc, "rule-break", "TOP-ISA-14",
                         f"JUMP at PC {plan.pc} with IMM0 = {mc.isa.get(plan.word, 'control', 'imm0')}"
                         " ([TOP-ISA-26]: a one-slot NOP)")

    def _hazard_rules(self, out, plan, row, col):
        """[TOP-HAZ-3] and [TOP-HAZ-6], counted in slots since the last
        reset (#125), reported in the consumer's slot cycle. Then the slot
        joins the history."""
        op = plan.op
        if op is not None:
            regs, bank = [], []
            for k, h in enumerate(reversed(self.hist), start=1):
                if k < HAZ3_SLOTS and h.reg is not None and h.reg in op.reads:
                    regs.append(f"{h.reg[0]}[{h.reg[1]}] written by PC {h.pc}, {k} slot(s) earlier")
                if (k < HAZ6_SLOTS and h.bank is not None and op.bank_read is not None
                        and h.bank == (op.bank_read, row, col)):
                    bank.append(f"bank {h.bank[0]} row {row} col {col} stored by PC {h.pc}, "
                                f"{k} slot(s) earlier")
            if regs:
                self._report(out, plan.pc, "rule-break", "TOP-HAZ-3", f"{op}: " + "; ".join(regs))
            if bank:
                self._report(out, plan.pc, "rule-break", "TOP-HAZ-6", f"{op}: " + "; ".join(bank))
        reg = bnk = None
        if op is not None:
            if op.bank_write is not None:
                bnk = (op.bank_write, row, col)
            else:
                reg = (op.dst.name, op.dst.idx)
        self.hist = (self.hist + [_Hist(self.cycle, plan.pc, reg, bnk)])[-(HAZ6_SLOTS - 1):]

    # S2 to S5 --------------------------------------------------------------

    def _s2(self, out, e, port, bank_data, removed=False):
        op = e.plan.op
        if removed and bank_data is None and op.bank_read is not None:
            return                      # removed at this edge; a bench may drive no data then
        vals, unwritten = mc.read_sources(op, port, bank_data)
        for f, i in [] if removed else unwritten:
            self._report(out, e.plan.pc, "unwritten-read", "TOP-ARCH-5",
                         f"{op} reads {f}[{i}], never written")
        raw = tuple(bank_data if s.kind == "bank" else port.get(s.name, s.idx) for s in op.srcs)
        if self.masks:
            e.marks = tuple(self._bank_mark if s.kind == "bank" else port.mark(s.name, s.idx)
                            for s in op.srcs)
        out.operand_reads.append(OperandRead(self.cycle, e.slot_cycle, e.plan.pc, op.word, str(op),
                                             "S2", op.srcs, raw, e.marks))
        e.vals = vals

    def _s4(self, out, e, port, removed=False):
        op = e.plan.op
        acc = None
        acc_mark = 0
        if op.acc is not None:
            a = port.get(*op.acc)
            if self.masks:
                acc_mark = port.mark(*op.acc)
            out.operand_reads.append(OperandRead(self.cycle, e.slot_cycle, e.plan.pc, op.word,
                                                 str(op), "S4", (mc.Operand(*op.acc),), (a,),
                                                 (acc_mark,) if self.masks else ()))
            if a is None and not removed:
                self._report(out, e.plan.pc, "unwritten-read", "TOP-ARCH-5",
                             f"{op} reads {op.acc[0]}[{op.acc[1]}], never written")
            if a is None:
                a = 0
            acc = fp.lanes(a)
        e.result = mc.result_write(op, mc.add_stage(op, e.vals, e.prod, acc))
        if self.masks:
            e.rmask = mk.result_mark(op, e.vals, e.marks, acc_mark)

    def _s5(self, out, e):
        res = e.result
        if res.bank_sel is not None:
            out.bank_wr = BankWrite(res.bank_sel, e.row, e.col, res.value, e.rmask)
        else:
            out.rf_write = RfWrite(res.file, res.idx, res.value, "S5", e.rmask)

    def _datapath_pipeline(self, out, cin):
        """S5, then S4, S3, S2 of the entries in flight, from the state held
        during the cycle. S5's write is what every read port sees through
        write-through. In a reset cycle the S5 entry still writes; the
        entries in S2 to S4 still read (case J of the theory of operation)
        but are removed at the edge, so nothing they compute reaches an
        output and a read of an entry never written there is not reported
        ([TOP-IF-4], "Counting slots across a reset")."""
        out.in_flight = tuple((f"S{k + 2}", e.plan.pc if e.plan.pc is not None else e.plan.hold_pc)
                              for k, e in enumerate(self.pipe) if e is not None)
        e2, e3, e4, e5 = self.pipe
        if e5 is not None and e5.plan.op is not None:
            self._s5(out, e5)
        removed = not cin.rst_n
        port = _WriteThrough(self.rf, out.rf_write, self.marks)
        if e4 is not None and e4.plan.op is not None:
            self._s4(out, e4, port, removed)
        if e3 is not None and e3.plan.op is not None:
            e3.prod = mc.mult_stage(e3.plan.op, e3.vals)
        if e2 is not None and e2.plan.op is not None:
            self._s2(out, e2, port, cin.bank_rd_data, removed)

    def _datapath_inorder(self, out, cin):
        """#114's stand-in: the slot issued last cycle runs S2 to S5 now,
        with the bank data of this cycle, against the register files as
        they are. In a reset cycle it is dropped."""
        e = self.pending
        self.pending = None
        if e is None or not cin.rst_n:
            return
        port = _WriteThrough(self.rf, None, self.marks)
        self._s2(out, e, port, cin.bank_rd_data)
        e.prod = mc.mult_stage(e.plan.op, e.vals)
        self._s4(out, e, port)
        self._s5(out, e)

    # the ports ---------------------------------------------------------------

    def _cfg(self, out, cin):
        """A configuration write takes effect only while idle ([TOP-IF-8],
        [TOP-IF-10]); one that breaks [TOP-IF-6] is ignored and reported.
        It never meets an S5 write: busy is 1 in every cycle with an entry
        in S5."""
        if not cin.cfg_wr_en:
            return
        if out.busy or cin.trig_valid:
            why = "busy = 1" if out.busy else "trig_valid = 1"
            self._report(out, None, "rule-break", "TOP-IF-6",
                         f"configuration write (sel {cin.cfg_wr_sel}, idx {cin.cfg_wr_idx}) "
                         f"while {why}: ignored ([TOP-IF-8])")
            return
        tgt = self._cfg_target(cin)
        if tgt is not None:
            width = mc.FILE_SHAPE[tgt[0]][1]
            out.rf_write = RfWrite(tgt[0], tgt[1], cin.cfg_wr_data & ((1 << width) - 1), "cfg")

    def _dbg(self, cin, wr):
        """[TOP-IF-11], [TOP-IF-12]: combinational, write-through,
        zero-extended; 0 for an unused select or index; None (not
        predicted) for an entry never written."""
        f = mc.SEL_CODES.get(cin.dbg_rd_sel)
        if f is None or not 0 <= cin.dbg_rd_idx < mc.FILE_SHAPE[f][0]:
            return 0
        if wr is not None and wr.file == f and wr.idx == cin.dbg_rd_idx:
            return wr.data
        return self.rf.get(f, cin.dbg_rd_idx)

    def _reset_edge(self):
        """[TOP-IF-4]: control state cleared, slots in flight removed; the
        register files keep their contents and flags ([TOP-ARCH-5]). The
        hazard slot count starts again (#125)."""
        self.ctl.reset()
        self.pending = None
        self.issued = []
        self.pipe = [None] * 4
        self.hist = []

    def _step_before_reset(self, cin):
        """[TOP-IF-13]: nothing is predicted up to and including the first
        cycle with rst_n = 0; the model starts at the edge that ends it,
        every written flag clear. bank_rd_en is 0 in a cycle with
        trig_valid = 0 or rst_n = 0 (item 4); otherwise not predicted. A
        trigger (outside a reset cycle, where it is ignored by [TOP-IF-1])
        or a configuration write in these cycles breaks the host rule of
        item 5 and is reported."""
        out = CycleOut(defined=False, predicting=False)
        if cin.trig_valid and cin.rst_n:
            self._report(out, None, "rule-break", "TOP-IF-13",
                         "trigger before the first reset has ended")
        if cin.cfg_wr_en:
            self._report(out, None, "rule-break", "TOP-IF-13",
                         "configuration write before the first reset has ended")
        if not cin.rst_n:
            self.started = True
            self._reset_edge()
        self.cycle += 1
        return out
