"""Host-side helpers around the model and the v1 bank. Owner: DV.

For tests that don't need to drive cycles one by one (unit testplan,
"The reference model's interface", Harness). Every call is a sequence of
`Model.step` cycles; nothing here reaches into the model's state.

    h = Harness()                         # Model() and Bank(), then one reset cycle
    h.load("SRF_A", 1, 0xBC00)            # a configuration write while idle ([TOP-IF-5])
    h.program(words)                      # CRF[0], CRF[1], ...
    h.bank.preload(0, row, col, value)    # the testbench is the bank
    h.run([(row, col), ...])              # one trigger per slot, then drain
    h.read("GRF_A", 0)                    # a debug read ([TOP-IF-11])

`h.outs` keeps every CycleOut, `h.reports` every Report; `h.slots()` the
slots issued, in order.
"""
from model import Model, CycleIn
from bank import Bank
import model_core as mc


def sel_of(f):
    return f if isinstance(f, int) else mc.FILE_SEL[f]


class Harness:
    def __init__(self, model=None, bank=None, reset=True):
        self.model = model if model is not None else Model()
        self.bank = bank if bank is not None else Bank()
        self.outs = []
        self.reports = []
        if reset:
            self.reset()

    def step(self, **inputs):
        """One cycle: the bank drives its data, the model steps, the bank
        takes the edge."""
        cin = CycleIn(bank_rd_data=self.bank.data_out(), **inputs)
        out = self.model.step(cin, bank_rd_mask=self.bank.mask_out())
        self.bank.edge(out)
        self.outs.append(out)
        self.reports += out.reports
        return out

    def reset(self, cycles=1):
        for _ in range(cycles):
            self.step(rst_n=0)

    def load(self, f, idx, value):
        """A configuration write in an idle cycle. Raises if the unit is
        busy, since the write would be ignored ([TOP-IF-8])."""
        out = self.step(cfg_wr_en=1, cfg_wr_sel=sel_of(f), cfg_wr_idx=idx, cfg_wr_data=int(value))
        if out.busy:
            raise RuntimeError("load() while busy: the write is ignored ([TOP-IF-8])")
        return out

    def program(self, words, base=0):
        for i, w in enumerate(words):
            self.load("CRF", base + i, w)

    def run(self, triggers, bubbles=0, drain=True):
        """One trigger per (row, col), with `bubbles` idle cycles after
        each; then, unless drain=False, idle cycles until busy = 0. Returns
        the CycleOuts of the trigger cycles."""
        outs = []
        for row, col in triggers:
            outs.append(self.step(trig_valid=1, trig_row=row, trig_col=col))
            for _ in range(bubbles):
                self.step()
        if drain:
            self.drain()
        return outs

    def drain(self, limit=64):
        for _ in range(limit):
            if self.step().busy == 0:
                return
        raise RuntimeError(f"still busy after {limit} idle cycles (a NOP or a loop left?)")

    def read(self, f, idx):
        """A debug read in an idle cycle: dbg_rd_data (None if the entry
        was never written)."""
        return self.step(dbg_rd_sel=sel_of(f), dbg_rd_idx=idx).dbg_rd_data

    def slots(self):
        return [o.slot for o in self.outs if o.slot is not None]

    def bank_writes(self):
        return [o.bank_wr for o in self.outs if o.bank_wr is not None]
