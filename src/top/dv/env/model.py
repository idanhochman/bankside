"""The bankside reference model: Model, CycleIn, CycleOut, Report. Owner: DV.

The interface is the unit testplan's "The reference model's interface"
(src/top/dv/unit_testplan.md): one call of `step` per clock cycle, taking
every input of interfaces.md for that cycle and returning what the unit
drives during it, then applying the rising edge at its end ([TOP-ARCH-11]),
reset last of all ([TOP-IF-4]).

    model = Model()                       # no defined state until the first reset ([TOP-IF-13])
    out = model.step(CycleIn(rst_n=0))    # the first reset cycle
    out = model.step(CycleIn(trig_valid=1, trig_row=3, trig_col=5, ...))

This file is #114's: the in-order stand-in (`inorder=True`, the only mode
so far). Every slot runs its whole datapath (model_core.execute) in the
cycle after its trigger, the cycle its bank data arrives in ([TOP-IF-2]),
and its write takes effect at the end of that cycle. So each instruction
sees the results of every earlier one: in-order execution, with no
pipeline, no hazards and no [TOP-HAZ-3] or [TOP-HAZ-6] reports. Programs
that keep every programming rule give the same results here as in the
pipeline (#115), which adds the cycle-level mode under this same interface
and keeps this one as `Model(inorder=True)`.

What is already cycle-exact here, because it doesn't depend on the
pipeline: the slot rule ([TOP-IF-1]), `bank_rd` in the slot's cycle
([TOP-IF-2]), `err_illegal` from the cycle after the illegal slot
([TOP-ISA-24]), `busy` ([TOP-IF-7]), which configuration writes take
effect ([TOP-IF-8], [TOP-IF-10]) and the debug read ([TOP-IF-11],
[TOP-IF-12]). What isn't: the cycle of a register-file write and of
`bank_wr` (here the cycle after the trigger; S5 is 4 cycles after it), and
a reset with slots in flight (here a slot whose trigger was in the cycle
before a reset cycle is dropped; the others have already executed).
"""
from dataclasses import dataclass, field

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
    mask: int = 0             # lane marks (#119); 0 while masks are off


@dataclass(frozen=True)
class RfWrite:
    file: str                 # GRF_A, GRF_B, SRF_M, SRF_A, CRF
    idx: int
    data: int
    source: str               # "S5" (a program's write) or "cfg" (the configuration port)
    mask: int = 0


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


class Model:
    def __init__(self, inorder=True, masks=False):
        if not inorder:
            raise NotImplementedError("the cycle-level model is #115; use inorder=True")
        if masks:
            raise NotImplementedError("lane masks are #119")
        self.inorder = inorder
        self.cycle = 0
        self.started = False          # True from the edge ending the first reset cycle
        self.rf = mc.RegFiles()
        self.ctl = mc.Control()
        self.pending = None           # (SlotPlan, row, col) issued last cycle, runs this cycle
        self.issued = []              # cycles of the slots issued since the last reset ([TOP-IF-7])
        self.predicting = True
        self.reports = []

    # -------------------------------------------------------------- helpers

    def _busy(self):
        """[TOP-IF-7], from state held during the cycle: a slot issued in
        one of the 4 cycles before (none of them a reset cycle: `issued` is
        cleared at reset), NOP slots left, or loop_active."""
        t = self.cycle
        recent = any(t - 4 <= c <= t - 1 for c in self.issued)
        return int(recent or self.ctl.nop_cnt != 0 or self.ctl.loop_active == 1)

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

    def step(self, cin):
        if not self.started:
            return self._step_before_reset(cin)
        out = CycleOut(defined=True, busy=self._busy(), err_illegal=self.ctl.err_illegal)

        # The slot issued last cycle runs now, with the bank data of this
        # cycle. In a reset cycle it is dropped (its entry would be in S2,
        # which the reset removes, [TOP-IF-4]).
        if self.pending is not None and cin.rst_n:
            plan, row, col = self.pending
            res, unwritten = mc.execute(plan.op, self.rf, cin.bank_rd_data)
            for f, i in unwritten:
                self._report(out, plan.pc, "unwritten-read", "TOP-ARCH-5",
                             f"{plan.op} reads {f}[{i}], never written")
            if res.bank_sel is not None:
                out.bank_wr = BankWrite(res.bank_sel, row, col, res.value)
            else:
                out.rf_write = RfWrite(res.file, res.idx, res.value, "S5")
        self.pending = None

        # S1: a slot ([TOP-IF-1]).
        plan = None
        if cin.trig_valid and cin.rst_n:
            plan = mc.plan_slot(self.ctl, self._crf(out, self.ctl.pc))
            out.slot = Slot(self.cycle, plan.kind, plan.pc, plan.word, plan.jump_pc,
                            plan.hold_pc, plan.next["pc"], plan.next["loop_active"],
                            plan.next["loop_cnt"], plan.next["nop_cnt"])
            if plan.kind == mc.OP:
                if plan.op.bank_read is not None:
                    out.bank_rd = BankRead(plan.op.bank_read, cin.trig_row, cin.trig_col)
                self.pending = (plan, cin.trig_row, cin.trig_col)

        # A configuration write takes effect only while idle ([TOP-IF-8],
        # [TOP-IF-10]); with an S5 write in the same cycle it can't, since
        # busy is 1 then.
        if cin.cfg_wr_en and not out.busy and not cin.trig_valid:
            tgt = self._cfg_target(cin)
            if tgt is not None:
                width = mc.FILE_SHAPE[tgt[0]][1]
                out.rf_write = RfWrite(tgt[0], tgt[1], cin.cfg_wr_data & ((1 << width) - 1), "cfg")

        out.dbg_rd_data = self._dbg(cin, out.rf_write)
        out.predicting = self.predicting

        # The edge at the end of the cycle.
        if out.rf_write is not None:
            self.rf.set(out.rf_write.file, out.rf_write.idx, out.rf_write.data)
        if plan is not None:
            self.ctl.apply(plan)
            self.issued.append(self.cycle)
            self.issued = self.issued[-4:]
        if not cin.rst_n:                       # reset last ([TOP-IF-4])
            self._reset_edge()
        self.cycle += 1
        return out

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
        register files keep their contents and flags ([TOP-ARCH-5])."""
        self.ctl.reset()
        self.pending = None
        self.issued = []

    def _step_before_reset(self, cin):
        """[TOP-IF-13]: nothing is predicted up to and including the first
        cycle with rst_n = 0; the model starts at the edge that ends it,
        every written flag clear. bank_rd_en is 0 in a cycle with
        trig_valid = 0 or rst_n = 0 (item 4); otherwise not predicted."""
        out = CycleOut(defined=False, predicting=False)
        if not cin.rst_n:
            self.started = True
            self._reset_edge()
        self.cycle += 1
        return out
