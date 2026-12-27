"""Helpers for the cycle-level model's tests (#115). Owner: DV.

Test-side code: it drives the model through the harness, cycle by cycle,
and reads its outputs. Nothing here computes an expected value; the tests
take those from the spec (model_cycle_cases.py, or written in the test from
a rule).
"""
import asm
from harness import Harness
from model import Model
from model_util import FILE_SEL, pack

NOP1 = asm.assemble("NOP 1").words[0]
ADDR = (0, 3)                               # the trigger address of the spec's cases (column 3)


def lane0(v):
    return None if v is None else int(v) & 0xFFFF


def words_of(program, allow=asm.WAIVABLE):
    """{pc: text} -> CRF words, NOP 1 in the gaps. Each line is assembled
    alone: the tests break rules on purpose, and the model is what reports
    them."""
    n = max(program) + 1
    return [asm.assemble(program[p], allow=allow).words[0] if p in program else NOP1
            for p in range(n)]


def load(h, entry, bits):
    """`GRF_A[1]` <- bits in every lane (lane 0 values), an SRF entry <- bits."""
    f, i = entry[:-3], int(entry[-2])
    h.load(FILE_SEL[f], i, pack([bits] * 16) if f.startswith("GRF") else bits)


def trace_bench(tr, model=None):
    """A harness for a theory-of-operation trace: the program, the values
    before it, the bank column; then slots at PC 0, 1, ... up to the first
    slot's PC (case J starts at PC 3) and idle cycles until busy = 0, so the
    table starts from idle."""
    h = Harness(model=model)
    h.program(words_of(tr.program))
    for e, bits in tr.init.items():
        if isinstance(e, tuple):
            h.bank.preload(0, ADDR[0], e[1], pack([bits] * 16))
        else:
            load(h, e, bits)
    first = next(c.s1_pc for c in tr.cycles if c.trig)
    for _ in range(first):
        h.step(trig_valid=1, trig_row=ADDR[0], trig_col=ADDR[1])
    h.drain()
    h.reports.clear()
    return h


def operand_str(o):
    return str(o)


def reads_at(out, stage):
    """{(pc, operand text): lane 0} of the operand reads of one cycle."""
    return {(r.pc, str(o)): lane0(v) for r in out.operand_reads if r.stage == stage
            for o, v in zip(r.operands, r.values)}


def run_trace(tr, model=None):
    """Drive the table cycle by cycle and check every cell it states:
    the slot's PC and bank request in S1, each S2 read and its value, the
    MAC accumulator in S4, the S5 write (and no write where S5 shows none),
    and the "after the edge" column (through the debug port, which is
    write-through, [TOP-IF-12], or the bank column). Returns (harness,
    {table cycle: model cycle}, [CycleOut])."""
    h = trace_bench(tr, model)
    dbg = {}
    if tr.after_of and "[" in tr.after_of:
        dbg = dict(dbg_rd_sel=FILE_SEL[tr.after_of[:-3]], dbg_rd_idx=int(tr.after_of[-2]))
    cyc, outs = {}, []
    for c in tr.cycles:
        cyc[c.cycle] = h.model.cycle
        out = h.step(rst_n=c.rst_n, trig_valid=c.trig, trig_row=ADDR[0], trig_col=ADDR[1], **dbg)
        outs.append(out)
        where = f"case {tr.letter} cycle {c.cycle}"
        if c.trig:
            assert out.slot is not None and out.slot.pc == c.s1_pc, where
        else:
            assert out.slot is None, where
        if c.s1_bank:
            assert out.bank_rd is not None and (out.bank_rd.row, out.bank_rd.col) == ADDR, where
        else:
            assert out.bank_rd is None, where
        want2 = {(pc, e): b for pc, e, b in c.reads}
        want2.update({(pc, "EVEN_BANK"): b for pc, b in c.bank_data})
        assert reads_at(out, "S2") == want2, where
        assert reads_at(out, "S4") == {(pc, e): b for pc, e, b in c.acc}, where
        s5 = out.rf_write if out.rf_write is not None and out.rf_write.source == "S5" else None
        if c.write is None:
            assert s5 is None and out.bank_wr is None, where
        elif c.write[1].startswith("col"):
            assert s5 is None and out.bank_wr is not None, where
            assert (out.bank_wr.col, lane0(out.bank_wr.data)) == (int(c.write[1][4:]), c.write[2]), where
        else:
            assert out.bank_wr is None and s5 is not None, where
            assert (f"{s5.file}[{s5.idx}]", lane0(s5.data)) == c.write[1:], where
        if c.after is not None:
            if dbg:
                assert lane0(out.dbg_rd_data) == c.after, where
            else:
                assert lane0(h.bank.column(0, ADDR[0], ADDR[1])) == c.after, where
    h.drain()
    return h, cyc, outs


def rule_reports(h):
    return [(r.rule, r.cycle) for r in h.reports if r.kind == "rule-break"]


def cycle_model():
    return Model(inorder=False)
