"""The cycle-level model: when each instruction writes, the pipeline
entries, busy, err_illegal, reset, the first reset, the rule reports, and
the cycle level against the in-order stand-in. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_cycle.py,
test_model_hazards.py, test_model_ports.py (#115)". Expected values are
written here from the spec's rules, or read from its tables (cases P, Q
and S of interfaces.md, model_cycle_cases.py). "In-order execution" is
`Model(inorder=True)` on the same stimulus.
"""
import pytest

import asm
import isa
import model_cycle_cases as mcc
from cycle_util import NOP1, lane0, load, rule_reports, words_of
from harness import Harness
from model import Model, CycleIn
from model_util import FILE_SEL, pack

f16 = mcc.fp16
TRIG = dict(trig_valid=1, trig_row=0, trig_col=3)
ILLEGAL = 0x30000000                                  # reserved opcode 3


def stepper(h):
    """h.step that also records (model cycle, CycleOut)."""
    recs = []

    def step(**kw):
        c = h.model.cycle
        o = h.step(**kw)
        recs.append((c, o))
        return o
    return step, recs


def load_all(h, rng=None, skip=()):
    """Every GRF and SRF entry written (distinct values), so no read is
    of an entry never written."""
    for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A"):
        for i in range(8):
            if f"{f}[{i}]" in skip:
                continue
            v = f16(0.5 + i) if rng is None else rng.getrandbits(16) & 0x7BFF
            load(h, f"{f}[{i}]", v)


# ------------------------------------------------------------------ timing


ONE_INSTR = ["MOV GRF_A[2], SRF_M[1]", "MOV GRF_B[2], GRF_A[1]", "MOV(RELU) GRF_A[2], GRF_B[1]",
             "MOV SRF_M[2], GRF_A[1]", "MOV SRF_A[2], SRF_M[1]", "MOV GRF_A[2], EVEN_BANK",
             "MOV GRF_B[2], ODD_BANK", "MOV EVEN_BANK, GRF_A[1]", "MOV ODD_BANK, GRF_B[1]",
             "FILL GRF_A[2], EVEN_BANK", "FILL ODD_BANK, GRF_B[1]", "ADD GRF_A[2], GRF_A[1], SRF_A[1]",
             "ADD GRF_B[2], EVEN_BANK, GRF_A[1]", "MUL GRF_A[2], GRF_A[1], SRF_M[1]",
             "MAD GRF_B[2], GRF_A[1], SRF_M[1], SRF_A[1]", "MAC GRF_B[2], GRF_A[1], SRF_M[1]"]


def test_timing_one_instruction():
    """[TOP-PIPE-1]: each kind of instruction issued in cycle c writes its
    destination in c + 4 and in no other cycle (a bank store on bank_wr, to
    its own trigger's address); NOP, EXIT and an illegal word write nothing.
    Then cases H, H' and I of the theory of operation (written from the
    text): two writes to one entry or one file land in cycles 5 and 6, one
    per cycle, in program order ([TOP-ARCH-4])."""
    for text in ONE_INSTR + ["NOP 1", "EXIT", ".word 0x30000000"]:
        h = Harness()
        h.program(asm.assemble(text + "\nEXIT", allow=("illegal",)).words)
        load_all(h)
        for s in (0, 1):
            h.bank.preload(s, 5, 7, pack([f16(0.25)] * 16))
            h.bank.preload(s, 0, 0, pack([f16(0.125)] * 16))
        step, recs = stepper(h)
        c = h.model.cycle
        step(trig_valid=1, trig_row=5, trig_col=7)
        step(trig_valid=1, trig_row=0, trig_col=0)            # EXIT, another address
        for _ in range(8):
            step()
        w = [(t, o.rf_write, o.bank_wr) for t, o in recs
             if (o.rf_write is not None and o.rf_write.source == "S5") or o.bank_wr is not None]
        d = isa.decode(asm.assemble(text, allow=("illegal",)).words[0])
        if d.name in ("NOP", "EXIT") or text.startswith(".word"):
            assert w == [], text
            continue
        assert len(w) == 1 and w[0][0] == c + 4, (text, [t for t, _, _ in w])
        dst = text.split()[1].rstrip(",")
        if "BANK" in dst:
            assert w[0][1] is None and (w[0][2].sel, w[0][2].row, w[0][2].col) == (
                0 if dst == "EVEN_BANK" else 1, 5, 7), text
        else:
            assert w[0][2] is None and f"{w[0][1].file}[{w[0][1].idx}]" == dst, text

    init = {"GRF_A[0]": f16(0.125), "GRF_A[1]": f16(0.5), "SRF_M[1]": f16(2.0)}
    for case, prog, want in [
        ("H", ["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "MOV GRF_A[0], SRF_M[1]"],
         [("GRF_A", 0, 1.0), ("GRF_A", 0, 2.0)]),
        ("H'", ["ADD GRF_A[0], EVEN_BANK, GRF_A[1]", "MOV GRF_A[0], SRF_M[1]"],
         [("GRF_A", 0, 1.25), ("GRF_A", 0, 2.0)]),
        ("I", ["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "MOV GRF_A[1], SRF_M[1]"],
         [("GRF_A", 0, 1.0), ("GRF_A", 1, 2.0)]),
    ]:
        h = Harness()
        h.program(asm.assemble("\n".join(prog + ["EXIT"])).words)
        for e, v in init.items():
            load(h, e, v)
        h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
        step, recs = stepper(h)
        c1 = h.model.cycle                                   # "cycle 1"
        for _ in range(3):
            step(**TRIG)
        for _ in range(8):
            step()
        got = [(t - c1 + 1, o.rf_write.file, o.rf_write.idx, lane0(o.rf_write.data))
               for t, o in recs if o.rf_write is not None]
        assert got == [(5, *want[0][:2], f16(want[0][2])), (6, *want[1][:2], f16(want[1][2]))], case
        final = {(f, i): v for f, i, v in want}
        for (f, i), v in final.items():
            assert lane0(h.read(FILE_SEL[f], i)) == f16(v), case


def _in_flight(slots, t):
    """[TOP-PIPE-4], written from the rule: the slots issued in cycles
    t - 1 to t - 4 are in S2 to S5 in cycle t (none here crosses a reset)."""
    return tuple((f"S{t - c + 1}", pc) for c, pc in sorted(slots, reverse=True) if 1 <= t - c <= 4)


def test_every_slot_entry(rng):
    """[TOP-PIPE-4], [TOP-PIPE-2], [TOP-IF-1]: an instruction, an illegal
    word, EXIT, each slot of a NOP and the NOP 1 slot of [TOP-ISA-27] each
    make one entry, which is in S2 to S5 in the next four cycles; a JUMP
    makes none ([TOP-ISA-4]); bubbles make none. The program below issues,
    slot by slot: MOV (PC 0), the illegal word (1), NOP 2 (2, two slots),
    MOV (3) twice through `JUMP -1, 1` (PC 4: no slot of its own), the
    NOP 1 that holds over the JUMP at PC 5 when the JUMP at PC 4 falls
    through to it, then EXIT (PC 6) with that JUMP resolved in its slot."""
    prog = ["MOV GRF_A[0], SRF_M[0]", ".word 0x30000000", "NOP 2", "MOV GRF_A[1], SRF_M[1]",
            "JUMP -1, 1", "JUMP -1, 0", "EXIT"]
    want_slots = [("OP", 0), ("ILL", 1), ("NOP", 2), ("NOPSLOT", 2), ("OP", 3), ("OP", 3),
                  ("HOLD", 5), ("EXIT", 6)]
    for trial in range(10):
        h = Harness()
        h.program(asm.assemble("\n".join(prog), allow=asm.WAIVABLE).words)
        load_all(h)
        step, recs = stepper(h)
        issued = []
        while len(issued) < len(want_slots):
            if trial and rng.random() < 0.4:
                step()                                       # a bubble
                continue
            o = step(**TRIG)
            issued.append((recs[-1][0], o.slot.hold_pc if o.slot.kind == "HOLD" else o.slot.pc))
            assert (o.slot.kind, issued[-1][1]) == want_slots[len(issued) - 1]
        for _ in range(6):
            step()
        last = None                                  # the latest slot before cycle t
        for t, o in recs:
            assert o.in_flight == _in_flight(issued, t), (trial, t)
            held = last is not None and (last.nop_cnt != 0 or last.loop_active == 1)
            assert o.busy == int(bool(o.in_flight) or held), (trial, t)   # [TOP-IF-7]
            if o.slot is not None:
                last = o.slot


# ------------------------------------------------------------------ against in-order execution


def _rand_legal(rng):
    name = rng.choice(["MOV", "MOV", "FILL", "ADD", "MUL", "MAD", "MAC"])
    combo = rng.choice(isa.legal_combinations(name))
    ops = []
    for fld in ("dst", "src0", "src1"):
        if fld in combo:
            n = combo[fld]
            ops.append(n if isa.is_bank(n) else f"{n}[{rng.randrange(4)}]")
    if name == "MAD":
        j = rng.randrange(4) if isa.is_bank(combo["src1"]) else int(ops[2].split("[")[1][0])
        ops.append(f"SRF_A[{j}]")
    relu = name == "MOV" and rng.random() < 0.3
    return f"{name}{'(RELU)' if relu else ''} " + ", ".join(ops)


def random_program(rng):
    """A random program that keeps every rule the assembler checks: legal
    instructions over 4 entries of each file and both banks, a NOP in front
    of any instruction that would read an entry written fewer than 3 slots
    earlier ([TOP-HAZ-3]), sometimes a loop; then EXIT. Retried until
    asm.assemble accepts it with every check on."""
    for _ in range(200):
        lines, recent = [], []                      # recent: writes of the last 2 slots
        n = rng.randrange(3, 12)
        loop_at = rng.randrange(n) if rng.random() < 0.4 else None
        for k in range(n):
            text = _rand_legal(rng)
            r, w = asm.reads_writes(asm.assemble(text).words[0])
            for d, prev in enumerate(reversed(recent), start=1):
                if r & prev:
                    lines.append(f"NOP {3 - d}")
                    recent = []
                    break
            lines.append(text)
            recent = (recent + [w])[-2:]
            if k == loop_at:
                body = rng.randrange(1, len(lines) + 1)
                lines.append(f"JUMP -{body}, {rng.randrange(1, 3)}")
                recent = []
        lines.append("EXIT")
        if len(lines) > 32:
            continue
        try:
            return lines, asm.assemble("\n".join(lines)).words
        except asm.AsmError:
            continue
    raise RuntimeError("no program in 200 tries")


def _run_stimulus(model, words, regs, cols, cycles, until_exit=False):
    h = Harness(model=model)
    h.program(words)
    for (f, i), v in regs.items():
        h.load(FILE_SEL[f], i, v)
    for (s, c), v in cols.items():
        h.bank.preload(s, 0, c, v)
    step, recs = stepper(h)
    for cin in cycles:
        o = step(**cin)
        if until_exit and o.slot is not None and o.slot.kind == "EXIT":
            break
    for _ in range(5):                               # the last entry leaves S5
        step()
    assert h.step().busy == 0
    state = {(f, i): h.read(FILE_SEL[f], i) for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A") for i in range(8)}
    return h, recs, state


def test_random_inorder(rng):
    """Random legal programs (the assembler's rule checks on), random
    bubbles, one bank row, random columns: the cycle-level model makes no
    report and ends with the same register files and bank columns as
    `Model(inorder=True)` ([TOP-PIPE-1], [TOP-PIPE-2], [TOP-HAZ-3],
    [TOP-HAZ-6], [TOP-ARCH-3]); its writes come in the same order with the
    same values, one per cycle at most, each 4 cycles after its slot. Runs
    whose addresses break [TOP-HAZ-6] (the assembler can't see it) are
    drawn again; how many is counted."""
    runs = redrawn = 0
    while runs < 80:
        lines, words = random_program(rng)
        regs = {(f, i): (pack([rng.getrandbits(16) & 0x7BFF for _ in range(16)]) if f.startswith("GRF")
                         else rng.getrandbits(16) & 0x7BFF)
                for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A") for i in range(8)}
        cols = {(s, c): pack([rng.getrandbits(16) & 0x7BFF for _ in range(16)]) for s in (0, 1) for c in range(8)}
        # the stimulus: random bubbles and columns, until EXIT issues
        cycles = []

        def gen():
            for _ in range(400):
                cin = {} if rng.random() < 0.3 else dict(trig_valid=1, trig_row=0, trig_col=rng.randrange(8))
                cycles.append(cin)
                yield cin
        stim = gen()
        hr, rr, sr = _run_stimulus(Model(inorder=True), words, regs, cols, stim, until_exit=True)
        hc, rc, sc = _run_stimulus(Model(), words, regs, cols, cycles)
        if any(r.rule == "TOP-HAZ-6" for r in hc.reports):
            redrawn += 1
            continue
        runs += 1
        assert hc.reports == [] and hr.reports == [], (lines, hc.reports)
        assert sc == sr, lines
        assert hc.bank.cols == hr.bank.cols, lines
        wr = lambda recs: [(o.rf_write.file, o.rf_write.idx, o.rf_write.data) if o.rf_write is not None
                           else ("bank", o.bank_wr.sel, o.bank_wr.col, o.bank_wr.data)
                           for _, o in recs if (o.rf_write is not None and o.rf_write.source == "S5")
                           or o.bank_wr is not None]
        assert wr(rc) == wr(rr), lines
        slot_at = {o.slot.cycle: o.slot for _, o in rc if o.slot is not None}
        for t, o in rc:
            if (o.rf_write is not None and o.rf_write.source == "S5") or o.bank_wr is not None:
                assert t - 4 in slot_at and slot_at[t - 4].kind == "OP", lines
    assert redrawn < runs, f"{redrawn} redrawn for {runs} runs"


# ------------------------------------------------------------------ busy


@pytest.mark.parametrize("letter", ["P", "Q", "S"])
def test_busy_cases(letter):
    """Cases P, Q and S of [TOP-IF-7], read from interfaces.md: per cycle
    the slot issued, the entries in S2 to S5 ([TOP-PIPE-4]), the NOP slots
    left, `busy`; then, one run per row, a configuration write in that
    cycle: it takes effect or is ignored as the table's last column says
    ([TOP-IF-8]); an ignored one makes one [TOP-IF-6] report."""
    prog, rows = mcc.busy_case(letter)
    words = asm.assemble(prog).words

    def bench():
        h = Harness()
        h.program(words)
        load_all(h, skip=("SRF_M[7]",))
        load(h, "SRF_M[7]", 0)
        h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
        for _ in range(6):
            h.step()
        h.reports.clear()
        return h

    h = bench()
    nop_left = 0
    for r in rows:
        o = h.step(**(TRIG if r.trig else {}))
        assert o.busy == r.busy, (letter, r.cycle)
        assert o.in_flight == r.in_flight, (letter, r.cycle)
        assert nop_left == r.nop_left, (letter, r.cycle)
        if r.trig:
            want = r.issued.split()
            assert o.slot.pc == int(want[1]), (letter, r.cycle)
            assert (o.slot.kind == "NOPSLOT") == (r.issued.endswith("NOP slot")), (letter, r.cycle)
            nop_left = o.slot.nop_cnt
        else:
            assert o.slot is None
    assert h.reports == []
    for k, row in enumerate(rows):
        h = bench()
        for r in rows:
            cfg = dict(cfg_wr_en=1, cfg_wr_sel=2, cfg_wr_idx=7, cfg_wr_data=0x1234) if r is row else {}
            o = h.step(dbg_rd_sel=2, dbg_rd_idx=7, **(TRIG if r.trig else {}), **cfg)
            if r is row:
                took = o.rf_write is not None and o.rf_write.source == "cfg"
                assert took == (row.cfg == "takes effect"), (letter, row.cycle)
                assert o.dbg_rd_data == (0x1234 if took else 0), (letter, row.cycle)
                assert [x.rule for x in o.reports] == ([] if took else ["TOP-IF-6"]), (letter, row.cycle)


def test_busy_loop_and_stop():
    """[TOP-IF-7] term 3, written from the rule. Case R: `loop_active` = 1
    holds busy through bubbles (8 here) and the configuration writes in
    them are ignored; the loop's last trigger clears it and busy falls 5
    cycles later. Case T: stopped inside a loop, busy stays 1 (30 idle
    cycles) until a reset cycle; it is 0 in the cycle after ([TOP-IF-4])."""
    for stop in (False, True):
        h = Harness()
        h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\nJUMP -1, 1\nEXIT").words)
        load_all(h)
        h.step(**TRIG)
        o = h.step(**TRIG)                          # the JUMP sets loop_active
        assert o.slot.loop_active == 1
        for _ in range(30 if stop else 8):
            o = h.step(cfg_wr_en=1, cfg_wr_sel=2, cfg_wr_idx=5, cfg_wr_data=0x1111)
            assert o.busy == 1 and (o.rf_write is None or o.rf_write.source == "S5")
        if stop:
            h.reset()
            assert h.step().busy == 0
            continue
        last = h.step(**TRIG)                       # falls through into EXIT
        assert last.slot.kind == "EXIT" and last.slot.loop_active == 0
        assert [h.step().busy for _ in range(6)] == [1, 1, 1, 1, 0, 0]


def test_busy_falling_edge(rng):
    """[TOP-IF-7] on random trigger sequences with random resets, over
    programs whose words are MOV, an illegal word or EXIT (no NOP, no
    JUMP), written from the rule: busy is 1 in cycle t exactly when a slot
    (a cycle with trig_valid = 1 and rst_n = 1) was issued in t - 4 to t - 1
    with no reset cycle from it to t - 1. So busy is 0 in the first
    trigger's cycle from idle and 1 from the next, 1 for l + 1 to l + 4
    after the last trigger l, 0 from l + 5, and 0 in the cycle after a
    reset; it doesn't depend on what the slots issue."""
    pool = ["MOV GRF_A[0], SRF_M[0]", ".word 0x30000000", "EXIT"]
    for _ in range(40):
        lines = [rng.choice(pool) for _ in range(rng.randrange(2, 10))] + ["EXIT"]
        h = Harness()
        h.program(asm.assemble("\n".join(lines), allow=("illegal",)).words)
        load_all(h)
        step, recs = stepper(h)
        ins = []
        for _ in range(rng.randrange(10, 60)):
            x = rng.random()
            cin = dict(rst_n=0) if x < 0.05 else TRIG if x < 0.5 else {}
            ins.append((h.model.cycle, cin))
            step(**cin)
        for _ in range(6):
            ins.append((h.model.cycle, {}))
            step()
        slot_c = [c for c, cin in ins if cin.get("trig_valid") and cin.get("rst_n", 1)]
        rst_c = [c for c, cin in ins if cin.get("rst_n", 1) == 0]
        for t, o in recs:
            want = any(t - 4 <= s <= t - 1 and not any(s <= r <= t - 1 for r in rst_c) for s in slot_c)
            assert o.busy == int(want), (lines, t)
        assert recs[-1][1].busy == 0


# ------------------------------------------------------------------ err_illegal, reset


def test_err_illegal_timing():
    """[TOP-ISA-24]: err_illegal is 0 in the illegal word's S1 cycle and 1
    from the next; sticky through EXIT and new runs; 0 in the cycle after a
    reset ([TOP-IF-4]), also when the reset cycle has a trigger and the PC
    holds an illegal word (the trigger is ignored, [TOP-IF-1]); a held-over
    JUMP's NOP 1 leaves it 0 ([TOP-ISA-27])."""
    h = Harness()
    h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\n.word 0x30000000\nEXIT", allow=("illegal",)).words)
    load_all(h)
    errs = [h.step(**TRIG).err_illegal for _ in range(3)] + [h.step().err_illegal]
    assert errs == [0, 0, 1, 1]
    assert [h.step(**TRIG).err_illegal for _ in range(3)] == [1, 1, 1]   # a new run: still 1
    assert all(h.step().err_illegal == 1 for _ in range(10))
    h.reset()
    assert h.step().err_illegal == 0

    # an illegal word at PC 0 and a trigger in the reset cycle
    h = Harness()
    h.program([ILLEGAL] + asm.assemble("EXIT").words)
    h.step(rst_n=0, **TRIG)
    h.step(rst_n=0, **TRIG)
    o = h.step()
    assert o.err_illegal == 0 and o.busy == 0
    o = h.step(**TRIG)
    assert o.slot.kind == "ILL" and o.slot.pc == 0 and o.err_illegal == 0
    assert h.step().err_illegal == 1

    # a held-over JUMP: NOP 1, err_illegal stays 0
    h = Harness()
    h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\nJUMP -1, 0\nJUMP -1, 0\nEXIT", allow=asm.WAIVABLE).words)
    load_all(h)
    outs = [h.step(**TRIG) for _ in range(3)] + [h.step()]
    assert [o.slot.kind for o in outs[:3]] == ["OP", "HOLD", "EXIT"]
    assert [o.err_illegal for o in outs] == [0, 0, 0, 0]


def test_reset_in_flight():
    """[TOP-IF-4], [TOP-PIPE-4]: a reset cycle with entries in S2 to S5. The
    entry in S5 writes at the end of the reset cycle (a register file; a
    bank store in the variant); those in S2 to S4 never write. Then the
    control state is clear: busy 0, the next slot at PC 0. The register
    files keep their contents ([TOP-ARCH-5]). Also inside a loop and inside
    a multi-cycle NOP, which keep busy at 1 until the reset."""
    for store in (False, True):
        # GRF_A[i] holds 0.5 + i, SRF_M[i] 0.5 + i: each MOV changes its entry
        first = "MOV EVEN_BANK, GRF_A[4]" if store else "MOV GRF_A[0], SRF_M[4]"
        prog = [first, "MOV GRF_A[1], SRF_M[5]", "MOV GRF_A[2], SRF_M[6]", "MOV GRF_A[3], SRF_M[7]", "EXIT"]
        h = Harness()
        h.program(asm.assemble("\n".join(prog)).words)
        load_all(h)
        h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
        before = {i: h.read(0, i) for i in range(4)}
        for _ in range(4):
            h.step(**TRIG)
        o = h.step(rst_n=0)                          # PC 0 in S5, PC 1 to 3 in S4 to S2
        if store:
            assert o.bank_wr is not None and o.rf_write is None
        else:
            assert o.rf_write is not None and (o.rf_write.file, o.rf_write.idx) == ("GRF_A", 0)
        o = h.step()
        assert o.busy == 0 and o.in_flight == ()
        h.drain()
        assert h.read(0, 0) == (before[0] if store else pack([f16(4.5)] * 16))
        for i in (1, 2, 3):
            assert h.read(0, i) == before[i]
        assert h.bank.column(0, 0, 3) == pack([f16(4.5 if store else 0.75)] * 16)
        o = h.step(**TRIG)
        assert o.slot.pc == 0

    for prog, n in [("MOV GRF_A[0], SRF_M[0]\nJUMP -1, 5\nEXIT", 3), ("NOP 20\nEXIT", 3)]:
        h = Harness()
        h.program(asm.assemble(prog).words)
        load_all(h)
        for _ in range(n):
            h.step(**TRIG)
        assert all(h.step().busy == 1 for _ in range(10))
        h.reset()
        assert h.step().busy == 0
        assert h.step(**TRIG).slot.pc == 0


def test_trigger_in_reset():
    """[TOP-IF-1], [TOP-IF-2], [TOP-IF-4]: a trigger in a reset cycle, also
    two in a row, at a PC holding a bank load and at one holding an illegal
    word: no bank request, no slot, no entry, err_illegal 0; the next slot
    fetches CRF[0]."""
    prog = "MOV GRF_A[0], SRF_M[0]\nMOV GRF_A[1], EVEN_BANK\n.word 0x30000000\nMOV GRF_A[2], EVEN_BANK\nEXIT"
    for pc in (1, 2):
        for n in (1, 2):
            h = Harness()
            h.program(asm.assemble(prog, allow=("illegal",)).words)
            load_all(h)
            h.bank.preload(0, 0, 3, pack([f16(0.75)] * 16))
            for _ in range(pc):
                h.step(**TRIG)
            outs = [h.step(rst_n=0, **TRIG) for _ in range(n)]
            assert all(o.bank_rd is None and o.slot is None for o in outs)
            o = h.step()
            assert o.in_flight == () and o.busy == 0 and o.err_illegal == 0
            assert h.step(**TRIG).slot.pc == 0


def test_first_reset(rng):
    """[TOP-IF-13]: nothing defined up to and including the first reset
    cycle, after 0 to 8 cycles of random inputs, with and without a trigger
    in the reset cycle; the trigger or configuration writes before it are
    each reported (the host rule, item 5). Then busy 0, err_illegal 0, no
    bank_wr; a configuration write in the first cycle takes effect; a
    trigger fetches CRF[0]; every written flag starts clear (a debug read
    returns None: not predicted, [TOP-ARCH-9])."""
    for late in range(9):
        for trig_in_reset in (0, 1):
            m = Model()
            outs, bad = [], 0
            for _ in range(late):
                cin = CycleIn(trig_valid=rng.randrange(2), cfg_wr_en=rng.randrange(2), cfg_wr_sel=7,
                              cfg_wr_idx=0, cfg_wr_data=NOP1, dbg_rd_sel=0)
                bad += cin.trig_valid + cin.cfg_wr_en
                outs.append(m.step(cin))
            outs.append(m.step(CycleIn(rst_n=0, trig_valid=trig_in_reset)))
            assert all(not o.defined and o.busy is None and o.err_illegal is None
                       and o.bank_wr is None and o.dbg_rd_data is None for o in outs)
            assert len([r for r in m.reports if r.rule == "TOP-IF-13"]) == bad
            h = Harness(model=m, reset=False)
            o = h.step(cfg_wr_en=1, cfg_wr_sel=7, cfg_wr_idx=0, cfg_wr_data=asm.assemble("EXIT").words[0],
                       dbg_rd_sel=0, dbg_rd_idx=0)
            assert o.defined and o.busy == 0 and o.err_illegal == 0 and o.bank_wr is None
            assert o.rf_write is not None and o.rf_write.source == "cfg"
            assert o.dbg_rd_data is None                      # GRF_A[0]: never written
            o = h.step(**TRIG)
            assert o.slot.pc == 0 and o.slot.kind == "EXIT"


# ------------------------------------------------------------------ rule reports


def test_rule_reports():
    """Each programming rule the model reports, broken once, makes exactly
    one report, in the cycle of the violating slot or write: [TOP-HAZ-3],
    [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14], [TOP-IF-6] and
    [TOP-IF-13]. (Runs that keep the rules make none: test_random_inorder.)"""
    def run(prog, triggers):
        h = Harness()
        h.program(asm.assemble(prog, allow=asm.WAIVABLE).words)
        load_all(h)
        h.bank.preload(0, 0, 3, pack([3] * 16))
        h.reports.clear()
        cyc = [h.step(**TRIG).slot.cycle for _ in range(triggers)]
        h.drain()
        return h, cyc

    h, c = run("MOV GRF_A[1], SRF_M[0]\nMOV GRF_A[2], GRF_A[1]\nEXIT", 3)
    assert rule_reports(h) == [("TOP-HAZ-3", c[1])]
    h, c = run("MOV EVEN_BANK, GRF_A[1]\nNOP 2\nMOV GRF_A[2], EVEN_BANK\nEXIT", 5)
    assert rule_reports(h) == [("TOP-HAZ-6", c[3])]
    # [TOP-ISA-6]: slot 4 resolves the JUMP at PC 1 inside the loop the JUMP
    # at PC 3 set in slot 3 (then the loop state is clear and the run stops)
    h, c = run("MOV GRF_A[0], SRF_M[0]\nJUMP -1, 0\nMOV GRF_A[1], SRF_M[1]\nJUMP -3, 1\nEXIT", 4)
    assert rule_reports(h) == [("TOP-ISA-6", c[3])]
    # [TOP-ISA-7]: case 9's shape
    h, c = run("MOV GRF_A[0], SRF_M[0]\nJUMP -1, 1\nJUMP -2, 0\nEXIT", 4)
    assert rule_reports(h) == [("TOP-ISA-7", c[2])]
    h, c = run("MOV GRF_A[0], SRF_M[0]\nJUMP -3, 1\nEXIT", 3)
    assert rule_reports(h) == [("TOP-ISA-14", c[1])]
    h = Harness()
    h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\nEXIT").words)
    load_all(h)
    h.step(**TRIG)
    t = h.model.cycle
    h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=1, cfg_wr_data=1)
    h.drain()
    assert rule_reports(h) == [("TOP-IF-6", t)]
    m = Model()
    m.step(CycleIn(trig_valid=1))
    m.step(CycleIn(rst_n=0))
    assert [(r.rule, r.cycle) for r in m.reports] == [("TOP-IF-13", 0)]


# ------------------------------------------------------------------ EXIT with a loop active


KERNEL1 = ["MOV GRF_A[0], EVEN_BANK", "MOV GRF_B[0], ODD_BANK", "MOV GRF_A[1], EVEN_BANK", "EXIT"]
KERNEL2 = ["MOV GRF_A[0], EVEN_BANK", "JUMP -1, 2", "EXIT"]


@pytest.mark.parametrize("case", ["G", "H"])
def test_exit_loop_cleared(case):
    """[TOP-ISA-5] when EXIT finds loop_active = 1, which only a CRF write
    between two triggers of one kernel can bring about ([TOP-IF-6] allows
    it while idle). Cases G and H of the guide's EXIT section, written into
    this test from the tables of PR #160 (#155), which has not merged
    (the test reads no guide text): after two triggers the host waits for
    busy = 0 and rewrites two CRF entries; the next triggers take the new
    JUMP into an EXIT, which clears the loop state, so busy falls, the
    host loads a second kernel (`JUMP -1, 2`) and its MOV runs 3 times.
    Each step's slot and loop state after are the bankside columns of the
    tables. A model whose EXIT kept the loop state (ANEMOS's, option 2)
    would stay busy and refuse the second kernel ([TOP-IF-8])."""
    rewrite = {"G": {1: "EXIT", 2: "JUMP -2, 1"}, "H": {0: "EXIT", 2: "JUMP -2, 1"}}[case]
    first = {  # steps 3, 4, ...: (kind, pc, jump pc, loop_active after, loop_cnt after or None)
        "G": [("OP", 0, 2, 1, 0), ("EXIT", 1, None, 0, None)],
        "H": [("EXIT", 0, 2, 0, None)],
    }[case]
    second = [("OP", 0, None, 0, None), ("OP", 0, 1, 1, 1), ("OP", 0, 1, 1, 0), ("EXIT", 2, 1, 0, None)]
    h = Harness()
    h.program(asm.assemble("\n".join(KERNEL1)).words)
    for s in (0, 1):
        for c in range(8):
            h.bank.preload(s, 0, c, pack([c + 16 * s] * 16))
    step, recs = stepper(h)

    def slot(want):
        o = step(trig_valid=1, trig_row=0, trig_col=len(recs) % 8)
        x = o.slot
        assert (x.kind, x.pc, x.jump_pc, x.loop_active) == want[:4], (case, want, x)
        if want[4] is not None:
            assert x.loop_cnt == want[4], (case, want)
        return o

    slot(("OP", 0, None, 0, None))
    slot(("OP", 1, None, 0, None))
    h.drain()
    for pc, text in rewrite.items():
        h.load(FILE_SEL["CRF"], pc, asm.assemble(text, allow=asm.WAIVABLE).words[0])
    for want in first:
        slot(want)
    last = h.model.cycle - 1
    for _ in range(4):
        assert step().busy == 1
    assert step().busy == 0, "busy still 1 five cycles after the EXIT: the loop state was kept"
    assert recs[-1][0] == last + 5
    h.program(asm.assemble("\n".join(KERNEL2)).words)      # raises if busy ([TOP-IF-8])
    for want in second:
        slot(want)
    h.drain()
    mov_runs = [o for _, o in recs if o.slot is not None and o.slot.kind == "OP" and o.slot.cycle > last]
    assert len(mov_runs) == 3
    assert h.reports == []
