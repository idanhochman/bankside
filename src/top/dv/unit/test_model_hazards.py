"""The cycle-level model's hazards: write-through, the accumulator bypass,
the two distance rules, their outcomes when broken, and the slot count
across a reset. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_cycle.py,
test_model_hazards.py, test_model_ports.py (#115)". The worked cases A, B,
D, E, F, J and K are read from the theory of operation's tables at run
time (model_cycle_cases.py) and checked cell by cell (cycle_util.run_trace);
the cases the text gives in prose (C, G, L, L') and the sweeps are written
here from the rules ([TOP-HAZ-1] to [TOP-HAZ-7], "Counting slots across a
reset"). Values that "equal in-order execution" are taken from
`Model(inorder=True)` on the same stimulus.
"""
import numpy as np
import pytest

import asm
import model_cycle_cases as mcc
from cycle_util import ADDR, NOP1, lane0, load, run_trace, rule_reports, words_of
from harness import Harness
from model import Model
from model_util import FILE_SEL, pack

f16 = mcc.fp16


def reports_by_rule(h):
    out = {}
    for r in h.reports:
        if r.kind == "rule-break":
            out.setdefault(r.rule, []).append(r)
    return out


def s5_writes(outs):
    return [(o.rf_write.file, o.rf_write.idx) for o in outs
            if o.rf_write is not None and o.rf_write.source == "S5"]


# ------------------------------------------------------------------ the worked cases


@pytest.mark.parametrize("letter", ["A", "D"])
def test_hazard_cases(letter):
    """Cases A ([TOP-HAZ-1], [TOP-HAZ-3] at its limit) and D ([TOP-HAZ-2],
    [TOP-HAZ-4]), cycle by cycle from the theory of operation's tables:
    each slot, each S2 read and its value, MAC's S4 accumulator read (the
    bypass), each S5 write, nothing written in any other cycle, and the
    "after the edge" column, which is each update one cycle after its edge
    ([TOP-ARCH-11]). No report: both keep the rules."""
    tr = mcc.theory_trace(letter)
    h, _, _ = run_trace(tr)
    assert h.reports == []


def _sweep_run(producer, consumer, k, init, inorder=False):
    """producer; NOP k-1; consumer, one trigger per cycle, no bubbles."""
    lines = [producer] + ([f"NOP {k - 1}"] if k > 1 else []) + [consumer, "EXIT"]
    h = Harness(model=Model(inorder=inorder))
    h.program([asm.assemble(l, allow=asm.WAIVABLE).words[0] for l in lines])
    for e, v in init.items():
        load(h, e, v)
    for c in range(32):
        h.bank.preload(0, 0, c, pack([f16(0.75)] * 16))
    h.run([ADDR] * (k + 2))
    return h


SWEEP_INIT = {"GRF_A[1]": f16(0.5), "GRF_A[2]": f16(3.0), "GRF_A[3]": f16(-1.25),
              "GRF_B[1]": f16(0.125), "GRF_B[2]": f16(0.25), "GRF_A[7]": f16(0.0),
              "SRF_M[0]": f16(1.0), "SRF_M[1]": f16(2.0), "SRF_M[2]": f16(3.0),
              "SRF_A[1]": f16(0.5)}

# Every producer of an S2 source; each writes GRF_A[1] (MAC: GRF_B[1]).
S2_PRODUCERS = ["MOV GRF_A[1], SRF_M[1]", "MOV(RELU) GRF_A[1], GRF_A[3]", "MOV GRF_A[1], EVEN_BANK",
                "FILL GRF_A[1], EVEN_BANK", "ADD GRF_A[1], GRF_A[2], GRF_A[2]",
                "MUL GRF_A[1], GRF_A[2], SRF_M[2]", "MAD GRF_A[1], GRF_A[2], SRF_M[1], SRF_A[1]",
                "MAC GRF_B[1], GRF_A[2], SRF_M[1]"]
# Every producer of the accumulator GRF_B[2].
ACC_PRODUCERS = ["MOV GRF_B[2], SRF_M[1]", "MOV GRF_B[2], GRF_A[2]", "ADD GRF_B[2], GRF_A[2], GRF_A[2]",
                 "MUL GRF_B[2], GRF_A[2], SRF_M[2]", "MAD GRF_B[2], GRF_A[2], SRF_M[1], SRF_A[1]",
                 "MAC GRF_B[2], GRF_A[2], SRF_M[1]"]


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_hazard_sweep(k):
    """The theory of operation's distance sweep, read from its table: the
    consumer k slots after the producer, for every producer. An S2 source
    (`MOV GRF_A[7], <entry>`) gets the old value at k = 1 and 2 and the
    in-order result at k = 3 and 4, with one [TOP-HAZ-3] report exactly
    when k < 3; MAC's accumulator always gets the in-order result and
    makes no report ([TOP-HAZ-2], [TOP-HAZ-4])."""
    s2_col, acc_col = mcc.sweep_table()[k]
    for prod in S2_PRODUCERS:
        entry = "GRF_B[1]" if prod.startswith("MAC") else "GRF_A[1]"
        cons = f"MOV GRF_A[7], {entry}"
        h = _sweep_run(prod, cons, k, SWEEP_INIT)
        ref = _sweep_run(prod, cons, k, SWEEP_INIT, inorder=True)
        got = h.read(FILE_SEL["GRF_A"], 7)
        new = ref.read(FILE_SEL["GRF_A"], 7)
        old = pack([SWEEP_INIT[entry]] * 16)
        assert new != old, prod
        assert got == {"ok": new, "old value": old}[s2_col], (prod, k)
        haz = reports_by_rule(h).get("TOP-HAZ-3", [])
        assert len(haz) == (1 if k < 3 else 0), (prod, k)
        assert set(reports_by_rule(h)) <= {"TOP-HAZ-3"}
    for prod in ACC_PRODUCERS:
        cons = "MAC GRF_B[2], GRF_A[1], SRF_M[2]"
        h = _sweep_run(prod, cons, k, SWEEP_INIT)
        ref = _sweep_run(prod, cons, k, SWEEP_INIT, inorder=True)
        assert acc_col == "ok"
        assert h.read(FILE_SEL["GRF_B"], 2) == ref.read(FILE_SEL["GRF_B"], 2), (prod, k)
        assert h.reports == [], (prod, k)


def test_haz5_broken(rng):
    """[TOP-HAZ-5]: case B from its table (the read meets the older write in
    flight: 2.0) with one [TOP-HAZ-3] report in PC 3's slot cycle; case C
    (a bubble after PC 1: the read meets PC 1's write, 4.0, still one
    report: k = 2 in slots); then random programs that break the rule:
    every S2 read returns the newest write to its entry whose S5 cycle is
    its cycle or earlier, and there is one report per violating slot."""
    tr = mcc.theory_trace("B")
    h, cyc, _ = run_trace(tr)
    assert rule_reports(h) == [("TOP-HAZ-3", cyc[4])]
    assert lane0(h.read(FILE_SEL["GRF_B"], 2)) == f16(2.0)

    # case C: the same program, a cycle without a trigger after PC 1
    h = Harness()
    h.program(words_of(tr.program))
    for e, v in tr.init.items():
        load(h, e, v)
    h.step(trig_valid=1)
    h.step(trig_valid=1)
    h.step()
    q = None
    for _ in range(2):
        q = h.step(trig_valid=1)
    h.drain()
    assert lane0(h.read(FILE_SEL["GRF_B"], 2)) == f16(4.0)
    assert rule_reports(h) == [("TOP-HAZ-3", q.slot.cycle)]

    for _ in range(60):
        random_broken_run(rng)


ENTRIES = [("GRF_A", i) for i in range(3)] + [("GRF_B", i) for i in range(2)] + [("SRF_M", 0), ("SRF_A", 0)]


def _rand_instr(rng):
    """A random legal MOV, ADD, MUL, MAD or MAC over a few entries, so
    producers and consumers meet often."""
    g = lambda f: f"{f}[{rng.randrange(3 if f == 'GRF_A' else 2 if f == 'GRF_B' else 1)}]"
    k = rng.randrange(6)
    if k == 0:
        return f"MOV {g('GRF_A')}, {g(rng.choice(['GRF_A', 'GRF_B', 'SRF_M']))}"
    if k == 1:
        return f"MOV {g('SRF_M')}, {g('GRF_A')}"
    if k == 2:
        return f"ADD {g(rng.choice(['GRF_A', 'GRF_B']))}, {g('GRF_A')}, {g('GRF_A')}"
    if k == 3:
        return f"MUL {g('GRF_A')}, {g('GRF_A')}, {g('SRF_M')}"
    if k == 4:
        return f"MAD {g('GRF_B')}, {g('GRF_A')}, SRF_M[0], SRF_A[0]"
    return f"MAC {g('GRF_B')}, {g('GRF_A')}, {g('SRF_M')}"


def random_broken_run(rng):
    lines = [_rand_instr(rng) for _ in range(rng.randrange(3, 9))] + ["EXIT"]
    words = [asm.assemble(l, allow=("HAZ-3",)).words[0] for l in lines]
    h = Harness()
    h.program(words)
    writes = {}                                     # (file, idx) -> [(cycle, value)]
    for f, i in ENTRIES:
        v = rng.getrandbits(16) & 0x7BFF
        writes[(f, i)] = [(h.model.cycle, pack([v] * 16) if f.startswith("GRF") else v)]
        load(h, f"{f}[{i}]", v)
    recs = []                                       # (model cycle, CycleOut)

    def step(**kw):
        recs.append((h.model.cycle, h.step(**kw)))

    for _ in range(len(lines)):
        step(trig_valid=1)
        while rng.random() < 0.3:
            step()
    for _ in range(6):
        step()
    for t, o in recs:
        if o.rf_write is not None:
            writes[(o.rf_write.file, o.rf_write.idx)].append((t, o.rf_write.data))
    for t, o in recs:
        for r in o.operand_reads:
            if r.stage != "S2":
                continue
            assert r.cycle == t and r.slot_cycle == t - 1
            for opnd, v in zip(r.operands, r.values):
                newest = [val for c, val in writes[(opnd.name, opnd.idx)] if c <= t][-1]
                assert v == newest, (lines, r)
    # one report per slot that reads an entry written by one of the 2 slots before it
    slots = [o.slot for _, o in recs if o.slot is not None]
    want = []
    for n, s in enumerate(slots):
        reads, _ = asm.reads_writes(s.word)
        before = [asm.reads_writes(p.word)[1] for p in slots[max(0, n - 2):n]]
        if any(reads & w for w in before):
            want.append(s.cycle)
    assert [c for _, c in rule_reports(h)] == want, lines
    assert {r for r, _ in rule_reports(h)} <= {"TOP-HAZ-3"}


@pytest.mark.parametrize("letter", ["E", "F"])
def test_bank_hazard_cases(letter):
    """Cases E ([TOP-HAZ-6] at its limit, the store first on the shared
    edge, [TOP-IF-3]) and F ([TOP-HAZ-7]: the read meets the older store in
    flight) from their tables, cycle by cycle; E makes no report, F one
    [TOP-HAZ-6] report in PC 3's slot cycle."""
    tr = mcc.theory_trace(letter)
    h, cyc, _ = run_trace(tr)
    assert rule_reports(h) == ([] if letter == "E" else [("TOP-HAZ-6", cyc[5])])


BANKS = {"EVEN_BANK": 0, "ODD_BANK": 1}


@pytest.mark.parametrize("bank", ["EVEN_BANK", "ODD_BANK"])
def test_bank_hazards(bank):
    """Case G (case F with a bubble after PC 1: the read meets PC 1's store,
    0.25, and the rule is still broken in slots, one report); the bank
    sweep k = 1 to 6 for each bank, with a load and with an ALU bank source
    as the reader: the column's old data below k = 4 with one [TOP-HAZ-6]
    report, the stored data from k = 4 with none; a read of another column
    is never reported."""
    sel = BANKS[bank]
    # case G, written from the text: case F with a bubble after PC 1
    tr = mcc.theory_trace("F")
    h = Harness()
    h.program(words_of(tr.program))
    for e, v in tr.init.items():
        if isinstance(e, tuple):
            h.bank.preload(0, ADDR[0], e[1], pack([v] * 16))
        else:
            load(h, e, v)
    for k in range(5):
        if k == 2:
            h.step()
        o = h.step(trig_valid=1, trig_row=ADDR[0], trig_col=ADDR[1])
    h.drain()
    assert lane0(h.read(FILE_SEL["GRF_A"], 0)) == f16(0.25)
    assert rule_reports(h) == [("TOP-HAZ-6", o.slot.cycle)]

    old, new = pack([f16(0.75)] * 16), pack([f16(0.5)] * 16)
    g = "GRF_A" if bank == "EVEN_BANK" else "GRF_B"         # the legal pairs of MOV
    for reader in [f"MOV {g}[0], {bank}", f"ADD GRF_A[0], {bank}, GRF_A[2]"]:
        for k in range(1, 7):
            for col in (3, 4):
                lines = [f"MOV {bank}, {g}[1]"] + ([f"NOP {k - 1}"] if k > 1 else []) + [reader, "EXIT"]
                h = Harness()
                h.program([asm.assemble(l).words[0] for l in lines])
                load(h, f"{g}[1]", f16(0.5))
                load(h, "GRF_A[2]", f16(0.0))
                for c in (3, 4):
                    h.bank.preload(sel, 0, c, old)
                trig = [(0, 3)] * k + [(0, col), (0, 3)]
                outs = h.run(trig)
                got = [r for o in h.outs for r in o.operand_reads if r.stage == "S2" and r.pc == len(lines) - 2]
                assert len(got) == 1
                want = old if (col == 4 or k < 4) else new
                assert got[0].values[0] == want, (reader, k, col)
                n = len(reports_by_rule(h).get("TOP-HAZ-6", []))
                assert n == (1 if col == 3 and k < 4 else 0), (reader, k, col)
                assert h.bank.column(sel, 0, 3) == new


# ------------------------------------------------------------------ counting across a reset


@pytest.mark.parametrize("letter", ["J", "K"])
def test_hazard_reset_cases(letter):
    """Cases J (the MOV is removed by the reset: the ADD reads 0.5 and
    GRF_B[0] = 1.0) and K (the MOV in S5 in the reset cycle writes: the ADD
    reads 2.0, GRF_B[0] = 4.0), cycle by cycle from their tables. Neither
    makes a report: the reset ends the slot count (#125)."""
    tr = mcc.theory_trace(letter)
    h, _, _ = run_trace(tr)
    assert rule_reports(h) == []


def test_hazard_reset_bank_cases():
    """Case L (the store in S5 in the reset cycle: the load gets 0.5) and
    L' (the reset in cycle 2 removes the store: the load gets the column's
    0.75), written from the text; neither is reported."""
    for reset_at, want in [(5, 0.5), (2, 0.75)]:
        h = Harness()
        h.program(words_of({0: "MOV GRF_A[0], EVEN_BANK", 3: "MOV EVEN_BANK, GRF_A[1]"}))
        load(h, "GRF_A[1]", f16(0.5))
        load(h, "GRF_A[0]", f16(0.0))
        h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
        h.bank.preload(0, 1, 0, 0)
        for _ in range(3):                           # PC 0 to 2, so the store is at PC 3
            h.step(trig_valid=1, trig_row=1, trig_col=0)
        h.drain()
        h.reports.clear()
        for cyc in range(1, 7):
            h.step(rst_n=int(cyc != reset_at), trig_valid=int(cyc in (1, 6)), trig_row=0, trig_col=3)
        h.drain()
        assert lane0(h.read(FILE_SEL["GRF_A"], 0)) == f16(want), reset_at
        assert rule_reports(h) == []


PAIRS = {  # name: (producer, consumer, the rule's limit in slots)
    "register": ("MOV GRF_A[1], SRF_M[0]", "MOV GRF_A[7], GRF_A[1]", 3),
    "bank": ("MOV EVEN_BANK, GRF_A[1]", "MOV GRF_A[7], EVEN_BANK", 4),
}


def _pair_run(pair, k, where):
    """The producer P and the consumer C k slots apart, one trigger per
    cycle, and one reset cycle `where`: "before" P, "between" the two
    slots (then C is at PC 0, after the reset), or d = 1 to 4 cycles after
    C. Returns (harness, P's cycle, C's cycle, reset cycle)."""
    prod, cons, _ = PAIRS[pair]
    nop = [f"NOP {k - 1}"] if k > 1 else []
    if where == "between":
        lines = [cons, prod] + nop + ["EXIT"]
    else:
        lines = [prod] + nop + [cons, "EXIT"]
    h = Harness()
    h.program([asm.assemble(l).words[0] for l in lines])
    load(h, "SRF_M[0]", f16(2.0))
    load(h, "GRF_A[1]", f16(0.5))
    load(h, "GRF_A[7]", f16(0.0))
    h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
    if where == "between":                           # C at PC 0 first, then idle
        h.step(trig_valid=1, trig_row=ADDR[0], trig_col=ADDR[1])
        h.drain()
        load(h, "GRF_A[7]", f16(0.0))
    h.reports.clear()
    h.outs.clear()
    trig = dict(trig_valid=1, trig_row=ADDR[0], trig_col=ADDR[1])
    if where == "before":
        h.step(rst_n=0)
    p = h.step(**trig).slot.cycle
    for _ in range(k - 1):
        h.step(**trig)
    if where == "between":
        r = h.model.cycle
        h.step(rst_n=0)
        q = h.step(**trig).slot.cycle
    else:
        q = h.step(**trig).slot.cycle
        r = None
        if where != "before":
            for _ in range(where - 1):
                h.step()
            r = h.model.cycle
            h.step(rst_n=0)
    for _ in range(8):
        h.step()
    return h, p, q, r


@pytest.mark.parametrize("pair", ["register", "bank"])
def test_hazard_reset_count(pair):
    """The counting rule of [TOP-HAZ-3] and [TOP-HAZ-6] across a reset
    (#125), for a register pair and a bank pair at k = 1 to 4, with the
    reset cycle before the producer, between the two slots, or 1 to 4
    cycles after the consumer: one report, in the consumer's slot cycle,
    exactly when the reset is not between them and k is below the limit
    (also when the reset then removes both); the consumer's read is the
    newest write that happens with an S5 cycle no later than the read
    ([TOP-HAZ-5], [TOP-HAZ-7]: a register read in S2, cycle q + 1; a bank
    read sampled at the end of S1, cycle q), where a write happens unless
    a reset cycle before its S5 cycle removes it ([TOP-IF-4]); and the
    consumer writes exactly when its own S5 cycle is not after the reset."""
    _, _, limit = PAIRS[pair]
    old, new = (f16(0.5), f16(2.0)) if pair == "register" else (f16(0.75), f16(0.5))
    for k in range(1, 5):
        for where in ["before", "between", 1, 2, 3, 4]:
            h, p, q, r = _pair_run(pair, k, where)
            tag = (pair, k, where)
            reported = where != "between" and k < limit
            rule = "TOP-HAZ-3" if pair == "register" else "TOP-HAZ-6"
            assert rule_reports(h) == ([(rule, q)] if reported else []), tag
            p_writes = r is None or r < p or p + 4 <= r
            read_at = q + 1 if pair == "register" else q
            seen = p_writes and p + 4 <= read_at
            rd = [x for o in h.outs for x in o.operand_reads if x.stage == "S2" and x.slot_cycle == q]
            assert len(rd) == 1, tag
            assert lane0(rd[0].values[0]) == (new if seen else old), tag
            c_writes = r is None or r < q or q + 4 <= r
            wrote = [o for o in h.outs if o.rf_write is not None and o.rf_write.source == "S5"
                     and (o.rf_write.file, o.rf_write.idx) == ("GRF_A", 7)]
            assert len(wrote) == int(c_writes), tag
            if c_writes and not reported:
                # no report: as in-order execution of the slots not removed
                assert lane0(wrote[0].rf_write.data) == (new if p_writes else old), tag
