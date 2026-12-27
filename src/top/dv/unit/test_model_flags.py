"""The model's written flags and unwritten-read reports. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_control.py and
test_model_flags.py". The rules: [TOP-ARCH-5] (a written flag per entry,
set by an S5 write or a configuration write that takes effect, never
cleared; a program read of an entry whose flag is clear is reported) and
[TOP-ARCH-9] (the model doesn't predict that value, so it stops
predicting); [TOP-IF-13] (the model starts at the end of the first reset
cycle, every flag clear).
"""
from harness import Harness
from model_util import Bench, pack, FILE_SEL

ONE = pack([0x3C00] * 16)


def unwritten(b):
    return [(r.kind, r.rule, r.pc) for r in b.reports]


def predicting(b):
    return [o.predicting for o in b.h.outs if o.defined]


def unwritten_s2_read():
    """An S2 source read of an entry never written: one report, in the
    slot's execution cycle, and predicting False from that cycle on."""
    b = Bench("MOV GRF_B[0], GRF_A[0]\nADD GRF_B[1], GRF_A[1], GRF_A[3]\nEXIT\n")
    b.load("GRF_A", 0, ONE)
    b.load("GRF_A", 1, ONE)
    b.run([(0, 0)] * 3)
    assert unwritten(b) == [("unwritten-read", "TOP-ARCH-5", 1)]
    assert "GRF_A[3]" in b.reports[0].detail
    p = predicting(b)
    first = p.index(False)
    assert all(p[:first]) and not any(p[first:])
    assert b.h.outs[[i for i, o in enumerate(b.h.outs) if o.reports][0]].predicting is False


def unwritten_srf_and_addend():
    """SRF sources too: MAD's SRF_A addend never written."""
    b = Bench("MAD GRF_A[0], GRF_A[1], GRF_B[1], SRF_A[1]\nEXIT\n")
    b.load("GRF_A", 1, ONE)
    b.load("GRF_B", 1, ONE)
    b.run([(0, 0)] * 2)
    assert unwritten(b) == [("unwritten-read", "TOP-ARCH-5", 0)]
    assert "SRF_A[1]" in b.reports[0].detail


def unwritten_mac_accumulator():
    """The MAC accumulator, read in S4 ([TOP-HAZ-2]), is a program read."""
    b = Bench("MAC GRF_B[4], GRF_A[0], GRF_A[1]\nEXIT\n")
    b.load("GRF_A", 0, ONE)
    b.load("GRF_A", 1, ONE)
    b.run([(0, 0)] * 2)
    assert unwritten(b) == [("unwritten-read", "TOP-ARCH-5", 0)]
    assert "GRF_B[4]" in b.reports[0].detail


def unwritten_crf():
    """The CRF entry of an executed slot: a 2-word program with no EXIT
    runs into CRF[2], never written."""
    b = Bench("MOV GRF_B[0], GRF_A[0]\nMOV GRF_B[1], GRF_A[0]\n")
    b.load("GRF_A", 0, ONE)
    b.run([(0, 0)] * 2, drain=False)
    assert b.reports == []
    b.h.step(trig_valid=1)
    assert unwritten(b) == [("unwritten-read", "TOP-ARCH-5", 2)]
    assert "CRF[2]" in b.reports[0].detail


def debug_read_unwritten():
    """A debug read of an entry never written: None (not predicted), no
    report; predicting stays True ([TOP-ARCH-5]: debug reads aren't
    reported)."""
    h = Harness()
    for f, n in (("GRF_A", 8), ("GRF_B", 8), ("SRF_M", 8), ("SRF_A", 8), ("CRF", 32)):
        for i in range(n):
            assert h.read(FILE_SEL[f], i) is None
    assert h.reports == [] and all(o.predicting for o in h.outs if o.defined)


def flags_set_by_writes():
    """A configuration write sets the flag; an S5 write sets the flag (a
    later instruction reads the entry the program wrote, with no report);
    a reset clears none ([TOP-ARCH-5])."""
    b = Bench("MOV GRF_B[0], GRF_A[0]\nMOV SRF_M[5], GRF_A[0]\nNOP 2\n"
              "ADD GRF_A[1], GRF_B[0], GRF_B[0]\nMUL GRF_A[2], GRF_A[0], SRF_M[5]\nEXIT\n")
    b.load("GRF_A", 0, ONE)
    b.h.reset(3)
    assert b.read("GRF_A", 0) == ONE                      # kept through reset
    b.run([(0, 0)] * 7)
    assert b.reports == []
    assert b.read("GRF_B", 0) == ONE and b.read("SRF_M", 5) == 0x3C00
    b.h.reset()
    b.run([(0, 0)] * 7)                                   # the flags survive the reset too
    assert b.reports == []


def flags_not_set_by_ignored_writes():
    """A configuration write that doesn't take effect sets no flag: while
    busy ([TOP-IF-8]), with an unused select or an index 8 to 31 of a GRF
    ([TOP-IF-10]), and before the end of the first reset cycle
    ([TOP-IF-13]): a program read of the entry is reported."""
    # while busy: in the cycle after the trigger
    b = Bench("MOV GRF_B[0], GRF_A[0]\nEXIT\n")
    b.load("GRF_A", 0, ONE)
    b.run([(0, 0)], drain=False)
    out = b.h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=5, cfg_wr_data=ONE)
    assert out.busy == 1 and (out.rf_write is None or out.rf_write.source != "cfg")
    b.h.drain()
    assert b.read("GRF_A", 5) is None
    b2 = Bench("MOV GRF_B[0], GRF_A[6]\nEXIT\n")
    b2.h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=14, cfg_wr_data=ONE)   # index 14 of GRF_A: nothing
    b2.h.step(cfg_wr_en=1, cfg_wr_sel=5, cfg_wr_idx=6, cfg_wr_data=ONE)    # select 5: nothing
    b2.h.step(trig_valid=1, cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=6, cfg_wr_data=ONE)  # with a trigger
    b2.h.drain()
    assert [r.detail for r in b2.reports if r.kind == "unwritten-read"] == [
        "MOV GRF_B[0], GRF_A[6] reads GRF_A[6], never written"]
    assert [r.rule for r in b2.reports if r.kind == "rule-break"] == ["TOP-IF-6"]   # #115

    # before the first reset: the write happens before the model starts
    h = Harness(reset=False)
    h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=0, cfg_wr_data=ONE)
    assert h.outs[-1].defined is False
    h.reset()
    assert h.read(0, 0) is None


def test_written_flags():
    """[TOP-ARCH-5], [TOP-ARCH-9], [TOP-IF-13]: each case above."""
    unwritten_s2_read()
    unwritten_srf_and_addend()
    unwritten_mac_accumulator()
    unwritten_crf()
    debug_read_unwritten()
    flags_set_by_writes()
    flags_not_set_by_ignored_writes()
