"""Unit tests of the lane masks and the VER-2 comparison (#119). Owner: DV.

Plan: src/top/dv/unit_testplan.md, "Masks and the comparison". Runs in CI
(no ANEMOS needed). Expected marks come from the rows of the system
testplan's intended-differences table and its masks paragraph
(src/top/dv/README.md, VER-2), written out in each test, not from
masks.py: the ReLU row marks 0xFC01 to 0xFFFF (not -0, #147), the
`MOV(RELU)` into an SRF or a bank row marks every lane with the sign bit
set, and the paragraph's travel rules. The comparison's rules are the
table's: NaN as a class ([TOP-FP-6]), 0x0000 and 0x8000 equal ([TOP-FP-5]),
marked lanes skipped and counted. The NaN verdict's cases are the NaN
row's.
"""
import random

import pytest

import anemos_runner as ar
import anemos_translate as at
import asm
import compare as cp
import isa
from anemos_kernels import KERNELS, by_group
from anemos_util import kernel, random_instr, regs_all
from harness import Harness
from model import BankWrite, Model
from model_util import nprng, pack, rand_fp16, unpack

NEG_NAN = (0xFC01, 0xFFFF, 0xFE00)
EDGES = [0x8000, 0xFC00, 0xFC01, 0xFFFF, 0xFBFF, 0x7C01, 0x7E00, 0x7FFF,
         0xFE00, 0x0000, 0xBC00, 0x3C00, 0x8001, 0xFD00, 0x7C00, 0xC000]


def grf_relu_marks(x):
    """The ReLU row: lanes whose input is 0xFC01 to 0xFFFF."""
    return sum(1 << l for l, v in enumerate(x) if 0xFC01 <= v <= 0xFFFF)


def sign_marks(x):
    """The `MOV(RELU)` into an SRF or a bank row: the sign bit."""
    return sum(1 << l for l, v in enumerate(x) if v & 0x8000)


class Run:
    """A straight program (bankside syntax, every rule kept) on
    Model(masks=True), one trigger per slot, all at one address."""

    def __init__(self, text, regs=(), bank=(), addr=(3, 4)):
        self.h = Harness(Model(masks=True))
        r = regs_all(random.Random(0))                    # every entry written: no unwritten read
        r.update(dict(regs))
        for (f, i), v in r.items():
            self.h.load(f, i, pack(v) if isinstance(v, list) else v)
        for k, v in dict(bank).items():
            self.h.bank.preload(*k, pack(v))
        words = asm.assemble(text).words
        self.h.program(words)
        n = sum(isa.slots(w) for w in words if isa.decode(w).name != "EXIT") + 1
        self.h.run([addr] * n)
        assert self.h.reports == [], self.h.reports

    def writes(self, f, i):
        """The S5 writes of entry (f, i), in order: (data, mask)."""
        return [(o.rf_write.data, o.rf_write.mask) for o in self.h.outs
                if o.rf_write is not None and o.rf_write.source == "S5"
                and (o.rf_write.file, o.rf_write.idx) == (f, i)]

    def mark(self, f, i):
        return self.h.model.marks.get((f, i), 0)

    def stores(self):
        return [(w.sel, w.row, w.col, w.data, w.mask) for w in self.h.bank_writes()]


def vec_with(rng, values):
    """16 lanes: every value given, in random lanes, the rest random."""
    v = [int(x) for x in rand_fp16(nprng(rng))]
    lanes = rng.sample(range(16), len(values))
    for l, x in zip(lanes, values):
        v[l] = x
    return v


# --- where marks are set -------------------------------------------------------------
def test_mask_relu_input(rng):
    """`MOV(RELU)` into a GRF marks exactly the lanes whose input is 0xFC01
    to 0xFFFF, not 0x8000, from a GRF, the bank and (broadcast) an SRF;
    every one of the 65536 inputs through the GRF path (4096 MOVs over
    16 lanes would be slow on the model, so the GRF -> GRF rule runs on
    every pattern through model_core and masks as the model calls them,
    and on the edges and a seeded sample through the model)."""
    import masks
    import model_core as mc
    import numpy as np
    op = mc.decode_op(asm.assemble("MOV(RELU) GRF_B[0], GRF_A[0]\nEXIT").words[0])
    allp = np.arange(65536, dtype=np.uint16).reshape(-1, 16)
    for row in allp:
        assert masks.result_mark(op, [row], (0,)) == grf_relu_marks(row.tolist())
    for x in (EDGES, vec_with(rng, EDGES[:8]), vec_with(rng, list(NEG_NAN) + [0x8000])):
        s = rng.choice([0xFC01, 0xFFFF, 0x8000, 0xBC00, 0x7E00])
        r = Run("MOV(RELU) GRF_B[0], GRF_A[0]\nMOV(RELU) GRF_A[1], EVEN_BANK\n"
                "MOV(RELU) GRF_A[2], SRF_M[1]\nEXIT", {("GRF_A", 0): x, ("SRF_M", 1): s},
                {(0, 3, 4): x})
        assert r.writes("GRF_B", 0)[0][1] == grf_relu_marks(x)
        assert r.writes("GRF_A", 1)[0][1] == grf_relu_marks(x)
        assert r.writes("GRF_A", 2)[0][1] == (0xFFFF if 0xFC01 <= s else 0)


def test_mask_relu_srf_bank(rng):
    """`MOV(RELU)` into an SRF or a bank marks every lane with the sign bit
    set ([TOP-ISA-30]); GRF -> SRF looks at lane 0 only ([TOP-ISA-29])."""
    for lane0 in (0x8000, 0xBC00, 0xFE00, 0x3C00, 0x7E00, 0x0000):
        x = vec_with(rng, [0xC000, 0x8000, 0xFC01])
        x[0] = lane0
        s = rng.choice([0x8000, 0xC500, 0x4500, 0x0000])
        r = Run("MOV(RELU) SRF_A[0], GRF_A[0]\nMOV(RELU) SRF_M[1], SRF_M[2]\n"
                "MOV(RELU) EVEN_BANK, GRF_A[0]\nEXIT", {("GRF_A", 0): x, ("SRF_M", 2): s})
        assert r.writes("SRF_A", 0)[0][1] == int(bool(lane0 & 0x8000)), hex(lane0)
        assert r.writes("SRF_M", 1)[0][1] == int(bool(s & 0x8000))
        (st,) = r.stores()
        assert st[4] == sign_marks(x)
        assert unpack(st[3]).tolist() == [0 if v & 0x8000 else v for v in x]   # values: [TOP-FP-8]


# --- how marks travel ------------------------------------------------------------------
def _marked(rng):
    """GRF_A[0]: random lanes, some of them negative NaNs (marked by the
    ReLU that puts them in GRF_A[1])."""
    x = vec_with(rng, list(NEG_NAN))
    return x, grf_relu_marks(x)


def test_mask_travels(rng):
    """Each rule of the masks paragraph, on the model: a lane-wise
    operation with a marked operand lane marks that result lane (ADD, MUL,
    MAD, MAC and its accumulator); GRF -> SRF takes lane 0's mark; an SRF
    broadcast of a marked entry marks 16 lanes (an ADD, MUL or MAC source,
    MAD's addend, MOV into a GRF); a bank store keeps the marks with the
    column and a load brings them back; a write of unmarked values, a
    configuration write and a preload clear them."""
    x, m = _marked(rng)
    neg = vec_with(rng, [])
    neg[0] = 0xC000                                          # lane 0 negative: an SRF mark through MOV(RELU)
    regs = {("GRF_A", 0): x, ("GRF_A", 5): neg}
    text = """
        MOV(RELU) GRF_A[1], GRF_A[0]        ; GRF_A[1]: marks m
        MOV(RELU) SRF_A[2], GRF_A[5]        ; SRF_A[2]: mark 1
        MOV(RELU) SRF_M[3], GRF_A[5]        ; SRF_M[3]: mark 1
        ADD GRF_B[0], GRF_A[1], GRF_A[2]    ; lane-wise: m
        MUL GRF_B[1], GRF_A[3], GRF_A[1]    ; m
        MAD GRF_B[2], GRF_A[1], GRF_A[4], SRF_A[4]   ; m
        MAC GRF_B[3], GRF_A[2], GRF_A[1]    ; m (sources)
        MOV GRF_B[4], GRF_A[1]              ; m (a copy)
        ADD GRF_A[6], GRF_A[2], SRF_A[2]    ; SRF broadcast: all
        MUL GRF_A[7], GRF_A[2], SRF_M[3]    ; all
        MAD GRF_B[5], GRF_A[2], GRF_A[3], SRF_A[3]   ; SRF_A[3] unmarked: 0
        MOV GRF_B[6], SRF_A[2]              ; all
        MOV SRF_M[4], GRF_A[1]              ; lane 0's mark
        MOV EVEN_BANK, GRF_A[1]             ; the column keeps m
        NOP 3
        MOV GRF_A[3], EVEN_BANK             ; the load brings m back
        MOV GRF_A[1], GRF_A[2]              ; unmarked value: cleared
        NOP 2
        MAC GRF_B[0], GRF_A[2], GRF_A[4]    ; the accumulator GRF_B[0] carries m
        EXIT
    """
    r = Run(text, regs)
    assert r.writes("GRF_A", 1) == [(r.writes("GRF_A", 1)[0][0], m), (r.writes("GRF_A", 1)[1][0], 0)]
    assert r.writes("SRF_A", 2)[0][1] == 1 and r.writes("SRF_M", 3)[0][1] == 1
    for f, i in (("GRF_B", 1), ("GRF_B", 2), ("GRF_B", 3), ("GRF_B", 4)):
        assert r.writes(f, i)[0][1] == m, (f, i)
    assert r.writes("GRF_B", 0) == [(r.writes("GRF_B", 0)[0][0], m), (r.writes("GRF_B", 0)[1][0], m)]
    for f, i in (("GRF_A", 6), ("GRF_A", 7), ("GRF_B", 6)):
        assert r.writes(f, i)[0][1] == 0xFFFF, (f, i)
    assert r.writes("GRF_B", 5)[0][1] == 0
    assert r.writes("SRF_M", 4)[0][1] == m & 1
    (st,) = r.stores()
    assert st[4] == m and r.h.bank.column_mask(0, 3, 4) == m
    assert r.writes("GRF_A", 3)[0][1] == m
    assert r.mark("GRF_A", 1) == 0
    # MAD's addend: a marked SRF_A broadcast marks 16 lanes
    r = Run("MOV(RELU) SRF_A[1], GRF_A[5]\nNOP 2\nMAD GRF_B[0], GRF_A[2], GRF_A[1], SRF_A[1]\n"
            "MAC GRF_B[1], GRF_A[2], SRF_M[1]\nEXIT", {("GRF_A", 5): neg, ("SRF_M", 1): 0x3C00})
    assert r.writes("GRF_B", 0)[0][1] == 0xFFFF and r.writes("GRF_B", 1)[0][1] == 0
    # GRF -> SRF with lane 0 unmarked and other lanes marked: no mark
    y = list(x)
    y[0] = 0x3C00
    r = Run("MOV(RELU) GRF_A[1], GRF_A[0]\nNOP 2\nMOV SRF_M[0], GRF_A[1]\nEXIT", {("GRF_A", 0): y})
    assert r.writes("GRF_A", 1)[0][1] == grf_relu_marks(y) != 0 and r.writes("SRF_M", 0)[0][1] == 0
    # a configuration write and a preload clear the marks
    r = Run("MOV(RELU) GRF_A[1], GRF_A[0]\nMOV(RELU) EVEN_BANK, GRF_A[5]\nEXIT", regs)
    assert r.mark("GRF_A", 1) == m and r.h.bank.column_mask(0, 3, 4) == sign_marks(neg)
    r.h.load("GRF_A", 1, 0)
    r.h.bank.preload(0, 3, 4, 0)
    assert r.mark("GRF_A", 1) == 0 and r.h.bank.column_mask(0, 3, 4) == 0


def _marked_nonzero(w):
    """Whether a write has a marked lane whose value isn't 0: a mark that
    travelled (a ReLU's own marked lanes hold +0)."""
    if w is None or not w.mask:
        return False
    if getattr(w, "file", "GRF").startswith("SRF"):
        return w.data != 0
    return any(w.mask >> l & 1 and v for l, v in enumerate(unpack(w.data)))


def _random_relu_kernels(rng, count):
    for i in range(count):
        # random instructions, most MOVs with R = 1, a NOP 3 after each so
        # that ANEMOS's timing excludes few of them
        lines = []
        for _ in range(rng.randint(2, 6)):
            ins = random_instr(rng)
            if ins.startswith("MOV ") and rng.random() < 0.7:
                ins = "MOV(RELU) " + ins[4:]
            lines += [ins, "NOP 3"]
        k = kernel(f"off{i}", lines + ["EXIT"], rng)
        for key, v in k.regs.items():
            if isinstance(v, list):
                for l in rng.sample(range(16), 4):
                    v[l] = rng.choice(NEG_NAN)
        yield k


def test_masks_off(rng):
    """Marks never change a value: on random translated kernels with
    negative NaNs in the data, and on the directed masked kernels of
    test_vs_anemos.py (on the model only, no ANEMOS), Model(masks=True)
    gives the same writes as Model(), and Model() gives no mark. Enough of
    the marked lanes hold values other than 0 (marks that travelled through
    arithmetic or a broadcast; a ReLU's own marked lanes hold +0) for a
    value change to show."""
    n = travelled = 0
    directed = [KERNELS[name].build(rng) for name in by_group("masked")]
    for k in list(_random_relu_kernels(rng, 40)) + directed:
        tr = at.translate(k, rng)
        if not tr.ok:
            assert k not in directed, [str(r) for r in tr.reasons]
            continue
        on, off = cp.run_model(tr, masks=True), cp.run_model(tr, masks=False)
        wr = lambda h: [(o.rf_write, o.bank_wr) for o in h.outs]
        strip = lambda ws: [(None if a is None else (a.file, a.idx, a.data), None if b is None else
                             (b.sel, b.row, b.col, b.data)) for a, b in ws]
        assert strip(wr(on)) == strip(wr(off))
        assert all((a is None or a.mask == 0) and (b is None or b.mask == 0) for a, b in wr(off))
        n += any((a is not None and a.mask) or (b is not None and b.mask) for a, b in wr(on))
        travelled += any(_marked_nonzero(a) or _marked_nonzero(b) for a, b in wr(on))
    assert n >= 5, f"only {n} kernels with a mark: the test is too weak"
    assert travelled >= 3, f"only {travelled} kernels with a marked lane other than 0: the test is too weak"


# --- the comparison ------------------------------------------------------------------------
def _bw(lanes, mask=0, addr=(0, 1, 2)):
    return BankWrite(*addr, pack(lanes), mask)


def _aw(lanes, addr=(0, 1, 2)):
    return ar.BankWrite(*addr, list(lanes), 0)


def test_compare_nan_class():
    """A NaN matches any NaN; a NaN against a number, or a different number,
    is a mismatch; 0x0000 and 0x8000 are equal, and counted."""
    assert cp.same_lane(0x7E00, 0x7FFF) and cp.same_lane(0x7E00, 0xFE02) and cp.same_lane(0x7C01, 0xFFFF)
    assert not cp.same_lane(0x7E00, 0x7C00) and not cp.same_lane(0x7E00, 0x3C00)
    assert not cp.same_lane(0x3C00, 0x3C01) and not cp.same_lane(0x7C00, 0xFC00)
    assert cp.same_lane(0x0000, 0x8000) and not cp.same_lane(0x8000, 0x8001)
    m = [0x7E00] * 4 + [0x8000] * 4 + [0x3C00] * 8
    a = [0x7FFF] * 4 + [0x0000] * 4 + [0x3C00] * 8
    c = cp.compare([_bw(m)], [_aw(a)])
    assert c.ok and (c.nan_lanes, c.zero_sign_lanes, c.lanes) == (4, 4, 16)
    a[12] = 0x7E00
    c = cp.compare([_bw(m)], [_aw(a)])
    assert c.mismatches == ["write 0 (0, 1, 2) lane 12: model 0x3C00, ANEMOS 0x7E00"]


def test_compare_masked():
    """Marked lanes are skipped and counted (and whether they differ); an
    unmarked mismatch fails and names the write, the lane and both values;
    the writes are an ordered sequence: a missing write or another
    address is a mismatch."""
    m = [0x0000] * 16
    a = [0xFE00] * 3 + [0x0000] * 13
    c = cp.compare([_bw(m, mask=0b1111)], [_aw(a)])
    assert c.ok and (c.masked_lanes, c.masked_differ) == (4, 3)
    c = cp.compare([_bw(m, mask=0b0011)], [_aw(a)])
    assert c.mismatches == ["write 0 (0, 1, 2) lane 2: model 0x0000, ANEMOS 0xFE00"]
    c = cp.compare([_bw(m), _bw(m)], [_aw(m)])
    assert c.mismatches == ["2 bank writes in the model, 1 in ANEMOS"]
    c = cp.compare([_bw(m), _bw(m, addr=(1, 1, 2))], [_aw(m), _aw(m)])
    assert c.mismatches == ["write 1: model at (bank, row, col) (1, 1, 2), ANEMOS at (0, 1, 2)"]


# --- the NaN verdict -------------------------------------------------------------------------
NAN = 0x7E00
NAN_CASES = [
    # (verdict, lines (guide syntax), registers over the finite load, bank column)
    (True, ["MUL GRF_A[2], GRF_A[0], GRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
     {("GRF_A", 1): [NAN] + [0x3C00] * 15}, None),
    (True, ["MUL GRF_A[2], EVEN_BANK, SRF_M[1]", "NOP 2", "MOV EVEN_BANK, GRF_A[2]", "EXIT"], {}, [NAN] * 16),
    (True, ["MAD GRF_A[2], GRF_A[0], GRF_A[1], SRF_A[1]", "NOP 2", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
     {("SRF_A", 1): 0xFE00}, None),
    (True, ["ADD GRF_A[2], GRF_A[0], SRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
     {("SRF_A", 1): NAN}, None),
    (True, ["MOV GRF_A[2], SRF_M[3]", "MOV EVEN_BANK, GRF_A[2]", "EXIT"], {("SRF_M", 3): NAN}, None),
    (True, ["MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("SRF_M", 0): NAN}, None),
    (True, ["MOV SRF_M[0], GRF_A[1]", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("GRF_A", 1): [NAN] * 16}, None),
    (True, ["MOV(RELU) GRF_A[0], EVEN_BANK", "NOP 1", "MUL GRF_B[0], GRF_A[0], GRF_A[1]", "NOP 1",
            "MOV ODD_BANK, GRF_B[0]", "EXIT"], {}, [0xFE00] + [0x3C00] * 15),
    (False, ["ADD GRF_A[2], GRF_A[0], GRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
     {("GRF_A", 1): [NAN] * 16}, None),
    (False, ["ADD GRF_A[2], EVEN_BANK, GRF_A[1]", "NOP 2", "MOV EVEN_BANK, GRF_A[2]", "EXIT"], {}, [NAN] * 16),
    (False, ["MAC GRF_B[2], EVEN_BANK, SRF_M[0]", "NOP 3", "MOV ODD_BANK, GRF_B[2]", "EXIT"],
     {("GRF_B", 2): [NAN] * 16}, None),
    (False, ["MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("SRF_M", 3): NAN, ("SRF_A", 0): NAN}, None),
    (False, ["MOV SRF_M[1], GRF_A[1]", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("GRF_A", 1): [0x3C00] + [NAN] * 15}, None),
    (False, ["MOV(RELU) GRF_A[0], EVEN_BANK", "NOP 1", "ADD GRF_B[0], GRF_A[0], GRF_A[1]", "NOP 1",
             "MOV ODD_BANK, GRF_B[0]", "EXIT"], {}, [0xFE00] + [0x3C00] * 15),
]


@pytest.mark.parametrize("want,lines,regs,col", NAN_CASES, ids=[f"{'nan' if c[0] else 'ok'}-{i}"
                                                                for i, c in enumerate(NAN_CASES)])
def test_nan_check(want, lines, regs, col):
    """The NaN row's cases on the model (no ANEMOS): a NaN into MUL or MAD
    (any operand), a NaN read from an SRF by any instruction, SRF_M[0]
    holding a NaN, a marked lane in one of those places: True. A NaN in a
    GRF or bank operand of ADD, a NaN accumulator of MAC, a NaN in another
    SRF entry nothing reads, a marked lane into ADD's GRF operand: False."""
    r = regs_all(random.Random(1))
    r.update(regs)
    k = kernel("nan", lines, regs=r)
    tr = at.translate(k, random.Random(1))
    assert tr.ok, [str(x) for x in tr.reasons]
    if col is not None:
        tr.bank_init = {key: list(col) for key in tr.bank_init}
    got, detail = cp.nan_check(tr)
    assert got == want, detail
