"""The model's FP16 behaviour against NumPy: ReLU, bit copies, rounding,
special cases and NaNs. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_ops.py and test_model_fp.py"
and 'What "against plain NumPy maths" means'. Expected values come from
np_oracle.py or are the spec's bits, written here; never from the model's
own fp16_lane.py.
"""
import ast
from pathlib import Path

import numpy as np
import pytest

import asm
import model_core as mc
import np_oracle as npo
from model_util import Bench, nprng, pack, unpack, rand_fp16

ALL = np.arange(1 << 16, dtype=np.uint32).astype(np.uint16)        # every pattern
NANS = np.array([s | e for s in (0, 0x8000) for e in range(0x7C01, 0x8000)], dtype=np.uint16)


def check(got, want, what):
    got = np.asarray(got, dtype=np.uint16)
    want = np.asarray(want, dtype=np.uint16)
    bad = np.nonzero(got != want)[0]
    assert bad.size == 0, (f"{what}: {bad.size} lanes differ, first: input index {int(bad[0])}, "
                           f"got 0x{int(got[bad[0]]):04X}, want 0x{int(want[bad[0]]):04X}")


# ------------------------------------------------------------------ vector sweeps


def sweep(patterns, line, kind):
    """Runs every pattern through a vector path, 16 lanes per instruction,
    8 instructions per run. `line(i)` is the instruction for entry/column
    i; `kind` says where the source goes and the result comes from:
    "grf" (GRF_A[i] -> GRF_B[i]), "load" (EVEN_BANK column i -> GRF_A[i]),
    "store" (GRF_A[i] -> EVEN_BANK column i). Returns the results, in the
    patterns' order."""
    cols = patterns.reshape(-1, 16)
    b = Bench("\n".join(line(i) for i in range(8)) + "\nEXIT\n")
    out = []
    for base in range(0, len(cols), 8):
        chunk = cols[base:base + 8]
        for i, c in enumerate(chunk):
            if kind == "load":
                b.bank("EVEN_BANK", 0, i, pack(c))
            else:
                b.load("GRF_A", i, pack(c))
        b.run([(0, i) for i in range(8)] + [(0, 31)])
        for i in range(len(chunk)):
            if kind == "grf":
                out.append(unpack(b.read("GRF_B", i)))
            elif kind == "load":
                out.append(unpack(b.read("GRF_A", i)))
            else:
                out.append(unpack(b.column("EVEN_BANK", 0, i)))
    assert b.reports == []
    return np.concatenate(out)


def fill_word(dst, src, relu, idx):
    f = {"dst": dst, "src0": src, "relu": relu}
    f["dst_idx" if dst.startswith("GRF") else "src0_idx"] = idx
    return f".word 0x{asm.encode('FILL', **f):08X}"


VECTOR_RELU = {
    "GRF -> GRF": (lambda i: f"MOV(RELU) GRF_B[{i}], GRF_A[{i}]", "grf"),
    "bank load": (lambda i: f"MOV(RELU) GRF_A[{i}], EVEN_BANK", "load"),
    "bank store": (lambda i: f"MOV(RELU) EVEN_BANK, GRF_A[{i}]", "store"),
}
VECTOR_COPY = {
    "MOV GRF -> GRF": (lambda i: f"MOV GRF_B[{i}], GRF_A[{i}]", "grf"),
    "MOV load": (lambda i: f"MOV GRF_A[{i}], EVEN_BANK", "load"),
    "MOV store": (lambda i: f"MOV EVEN_BANK, GRF_A[{i}]", "store"),
    "FILL load": (lambda i: f"FILL GRF_A[{i}], EVEN_BANK", "load"),
    "FILL store": (lambda i: f"FILL EVEN_BANK, GRF_A[{i}]", "store"),
    "FILL load, R = 1": (lambda i: fill_word("GRF_A", "EVEN_BANK", 1, i), "load"),
    "FILL store, R = 1": (lambda i: fill_word("EVEN_BANK", "GRF_A", 1, i), "store"),
}


# ------------------------------------------------------------------ scalar paths

# The SRF paths move one 16-bit value per instruction, so all 65536 patterns
# would be 65536 instructions per path: too slow through Model.step for the
# CI budget. All 65536 go through the model's datapath (model_core.execute,
# the code Model.step runs for the slot), and a seeded sample of 2048,
# with every NaN with the sign bit set among the special ones, goes through
# Model.step and the harness.
SCALAR = {   # name: (instruction, source file, kind of source, destination file)
    "GRF -> SRF": ("MOV SRF_M[1], GRF_A[1]", "GRF_A", "SRF_M"),
    "SRF -> GRF": ("MOV GRF_B[1], SRF_A[1]", "SRF_A", "GRF_B"),
    "SRF -> SRF": ("MOV SRF_A[1], SRF_M[1]", "SRF_M", "SRF_A"),
}


def scalar_core(text, src_file, patterns, other):
    """Every pattern through model_core.execute for one SRF path. A GRF
    source holds the pattern in lane 0 and `other` in lanes 1 to 15."""
    op = mc.decode_op(asm.assemble(text).words[0])
    rf = mc.RegFiles()
    out = np.empty(len(patterns), dtype=np.uint16)
    for n, p in enumerate(patterns):
        v = int(p)
        if src_file.startswith("GRF"):
            v = pack([v] + list(other))
        rf.set(src_file, 1, v)
        res, unwritten = mc.execute(op, rf, None)
        assert unwritten == []
        val = res.value
        out[n] = val & 0xFFFF
        if res.file.startswith("GRF"):            # broadcast: every lane the same
            assert all(x == out[n] for x in unpack(val)), text
    return out


def scalar_harness(text, src_file, dst_file, patterns, other):
    b = Bench(text + "\nEXIT\n")
    out = []
    for p in patterns:
        v = int(p)
        b.load(src_file, 1, pack([v] + list(other)) if src_file.startswith("GRF") else v)
        b.run([(0, 0), (0, 0)])
        r = b.read(dst_file, 1)
        if dst_file.startswith("GRF"):
            lanes = unpack(r)
            assert (lanes == lanes[0]).all(), f"{text}: not broadcast"
            r = int(lanes[0])
        out.append(r)
    assert b.reports == []
    return np.array(out, dtype=np.uint16)


def sample(rng):
    g = nprng(rng)
    special = np.array([0x0000, 0x8000, 0x7C00, 0xFC00, 0x7E00, 0x7C01, 0x0001, 0x8001, 0x7BFF,
                        0xFBFF, 0x3C00, 0xBC00], dtype=np.uint16)
    neg_nans = np.arange(0xFC01, 0x10000, dtype=np.uint32).astype(np.uint16)
    rest = g.choice(ALL, 2048 - len(special) - 64, replace=False).astype(np.uint16)
    return np.concatenate([special, g.choice(neg_nans, 64, replace=False).astype(np.uint16), rest])


# ------------------------------------------------------------------ tests


@pytest.mark.parametrize("path", list(VECTOR_RELU) + list(SCALAR))
def test_relu_exhaustive(rng, path):
    """[TOP-FP-8], [TOP-ISA-30]: all 65536 patterns through MOV(RELU) into
    a GRF, a bank and an SRF, against the sign-bit oracle. The SRF paths
    (and SRF -> GRF): all 65536 through the datapath, 2048 through
    Model.step; for GRF -> SRF the other lanes hold random values of
    either sign, so a ReLU of the wrong lane shows."""
    if path in VECTOR_RELU:
        line, kind = VECTOR_RELU[path]
        check(sweep(ALL, line, kind), npo.relu(ALL), f"MOV(RELU) {path}")
        return
    text, src, dst = SCALAR[path]
    text = text.replace("MOV", "MOV(RELU)")
    other = rand_fp16(nprng(rng), 15)
    check(scalar_core(text, src, ALL, other), npo.relu(ALL), f"{text} (datapath)")
    s = sample(rng)
    check(scalar_harness(text, src, dst, s, other), npo.relu(s), f"{text} (Model.step)")


@pytest.mark.parametrize("path", list(VECTOR_COPY) + list(SCALAR))
def test_copy_bits_exhaustive(rng, path):
    """[TOP-FP-9], [TOP-ISA-16]: all 65536 patterns, the 2046 NaNs among
    them, through MOV with R = 0 and FILL (R = 0 and 1): unchanged. The
    SRF paths (GRF -> SRF lane 0, [TOP-ISA-29]; SRF -> GRF broadcast,
    [TOP-ISA-11]; SRF -> SRF) as in test_relu_exhaustive."""
    if path in VECTOR_COPY:
        line, kind = VECTOR_COPY[path]
        got = sweep(ALL, line, kind)
        check(got, ALL, path)
        assert np.count_nonzero(np.isin(got, NANS)) == 2046
        return
    text, src, dst = SCALAR[path]
    other = rand_fp16(nprng(rng), 15)
    check(scalar_core(text, src, ALL, other), ALL, f"{text} (datapath)")
    s = sample(rng)
    check(scalar_harness(text, src, dst, s, other), s, f"{text} (Model.step)")


def test_unfused_witness():
    """[TOP-FP-3]: the plan's two witnesses. MAD with a = b = 0x3C02 and
    c = 0xBC00: unfused 0x1C00, fused would give 0x1C01. Two MACs of
    2^-11 onto 1.0: each sum a tie to even, so 0x3C00; the products added
    first would give 0x3C01."""
    a = np.full(16, 0x3C02, dtype=np.uint16)
    c = np.full(16, 0xBC00, dtype=np.uint16)
    want = npo.mad(a, a, c)
    assert (want == 0x1C00).all()                       # the oracle, checked once by hand
    b = Bench("MAD GRF_A[0], GRF_A[1], GRF_B[1], SRF_A[1]\nEXIT\n")
    b.load("GRF_A", 1, pack(a))
    b.load("GRF_B", 1, pack(a))
    b.load("SRF_A", 1, 0xBC00)
    b.run([(0, 0)] * 2)
    check(unpack(b.read("GRF_A", 0)), want, "MAD witness")

    one = np.full(16, 0x3C00, dtype=np.uint16)
    tiny = np.full(16, 0x1000, dtype=np.uint16)          # 2^-11
    want = npo.mac_chain(one, [(tiny, one), (tiny, one)])
    assert (want == 0x3C00).all()
    b = Bench("MAC GRF_B[0], GRF_A[1], GRF_B[1]\nMAC GRF_B[0], GRF_A[1], GRF_B[1]\nEXIT\n")
    b.load("GRF_B", 0, pack(one))
    b.load("GRF_A", 1, pack(tiny))
    b.load("GRF_B", 1, pack(one))
    b.run([(0, 0)] * 3)
    check(unpack(b.read("GRF_B", 0)), want, "MAC order witness")
    assert b.reports == []


def run_alu(text, loads, triggers=2):
    b = Bench(text + "\nEXIT\n")
    for (f, i), v in loads.items():
        b.load(f, i, v)
    b.run([(0, 0)] * triggers)
    assert b.reports == []
    return b


GRID = np.array([0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x83FF, 0x0400, 0x8400,
                 0x7BFF, 0xFBFF, 0x3C00, 0xBC00, 0x3C01, 0x1000, 0x7C00, 0xFC00,
                 0x7E00, 0xFE00, 0x7C01, 0xFD55], dtype=np.uint16)


def grid_pairs():
    a, b = np.meshgrid(GRID, GRID, indexing="ij")
    a, b = a.ravel(), b.ravel()
    pad = -len(a) % 16
    return (np.concatenate([a, a[:pad]]).reshape(-1, 16),
            np.concatenate([b, b[:pad]]).reshape(-1, 16))


def test_fp_classes(rng):
    """[TOP-FP-1], [TOP-FP-2], [TOP-FP-4], [TOP-FP-5]: ADD, MUL, MAD, MAC
    over the class grid (every pair of ±0, ±smallest and largest subnormal
    and normal, ±1, 1 + ulp, 2^-11, ±Inf, NaNs), and directed cases: ties
    to even, overflow to ±Inf, subnormal results, x + (-x) = +0,
    (-0) + (-0) = -0, the product's sign."""
    A, B = grid_pairs()
    g = nprng(rng)
    for a, b in zip(A, B):
        c = int(g.choice(GRID))
        loads = {("GRF_A", 1): pack(a), ("GRF_B", 1): pack(b), ("SRF_A", 1): c,
                 ("GRF_B", 0): pack(b[::-1])}
        bn = run_alu("ADD GRF_A[0], GRF_A[1], GRF_B[1]\nMUL GRF_A[2], GRF_A[1], GRF_B[1]\n"
                     "MAD GRF_A[3], GRF_A[1], GRF_B[1], SRF_A[1]\nMAC GRF_B[0], GRF_A[1], GRF_B[1]",
                     loads, triggers=5)
        check(unpack(bn.read("GRF_A", 0)), npo.add(a, b), "ADD grid")
        check(unpack(bn.read("GRF_A", 2)), npo.mul(a, b), "MUL grid")
        check(unpack(bn.read("GRF_A", 3)), npo.mad(a, b, np.full(16, c, np.uint16)), "MAD grid")
        check(unpack(bn.read("GRF_B", 0)), npo.mac_chain(b[::-1], [(a, b)]), "MAC grid")

    # Directed cases, with the spec's bits written here (and the oracle agreeing).
    cases = [  # (op, a, b, result)
        ("ADD", 0x3C00, 0x1000, 0x3C00),   # 1 + 2^-11: a tie, to even
        ("ADD", 0x3C01, 0x1000, 0x3C02),   # (1 + ulp) + 2^-11: a tie, to even (up)
        ("ADD", 0x7BFF, 0x7BFF, 0x7C00),   # overflow to +Inf
        ("ADD", 0xFBFF, 0xFBFF, 0xFC00),   # overflow to -Inf
        ("MUL", 0x7BFF, 0x4000, 0x7C00),   # 65504 x 2 -> +Inf
        ("MUL", 0x0400, 0x3800, 0x0200),   # smallest normal x 0.5: a subnormal
        ("MUL", 0x0001, 0x3800, 0x0000),   # smallest subnormal x 0.5: a tie, to even (0)
        ("MUL", 0x0003, 0x3800, 0x0002),   # 3 x 2^-25: a tie, to even (2)
        ("ADD", 0x0001, 0x8001, 0x0000),   # x + (-x) = +0
        ("ADD", 0x3C00, 0xBC00, 0x0000),
        ("ADD", 0x8000, 0x8000, 0x8000),   # (-0) + (-0) = -0
        ("ADD", 0x0000, 0x8000, 0x0000),   # (+0) + (-0) = +0
        ("MUL", 0x8000, 0x3C00, 0x8000),   # the sign is the XOR
        ("MUL", 0xBC00, 0xBC00, 0x3C00),
        ("MUL", 0x0000, 0xFC00, 0x7E00),   # 0 x -Inf
        ("ADD", 0x7C00, 0xFC00, 0x7E00),   # Inf - Inf
        ("MUL", 0xFC00, 0x3C00, 0xFC00),
    ]
    a = np.array([c[1] for c in cases] + [0] * (16 - len(cases) % 16), dtype=np.uint16)
    b = np.array([c[2] for c in cases] + [0] * (16 - len(cases) % 16), dtype=np.uint16)
    for k in range(0, len(cases), 16):
        aa, bb = a[k:k + 16], b[k:k + 16]
        bn = run_alu("ADD GRF_A[0], GRF_A[1], GRF_B[1]\nMUL GRF_A[2], GRF_A[1], GRF_B[1]",
                     {("GRF_A", 1): pack(aa), ("GRF_B", 1): pack(bb)}, triggers=3)
        add, mul = unpack(bn.read("GRF_A", 0)), unpack(bn.read("GRF_A", 2))
        for l, (op, x, y, r) in enumerate(cases[k:k + 16]):
            got = add[l] if op == "ADD" else mul[l]
            ref = (npo.add if op == "ADD" else npo.mul)([x], [y])[0]
            assert ref == r, f"the oracle disagrees with the spec on {op} 0x{x:04X}, 0x{y:04X}"
            assert got == r, f"{op} 0x{x:04X}, 0x{y:04X}: got 0x{int(got):04X}, want 0x{r:04X}"


def test_nan_canonical():
    """[TOP-FP-6]: every NaN pattern as each operand of ADD and MUL, as the
    product operands and the addend of MAD, and as the product and the
    accumulator of MAC; and 0 x ±Inf, Inf - Inf: exactly 0x7E00."""
    nan_cols = NANS.reshape(-1, 2)                     # 1023 x 2; padded to lanes below
    vecs = np.concatenate([NANS, NANS[:-len(NANS) % 16]]).reshape(-1, 16)
    one = np.full(16, 0x3C00, dtype=np.uint16)
    canon = np.full(16, 0x7E00, dtype=np.uint16)
    text = ("ADD GRF_A[0], GRF_A[1], GRF_B[1]\nADD GRF_A[2], GRF_B[1], GRF_A[1]\n"
            "MUL GRF_A[3], GRF_A[1], GRF_B[1]\nMUL GRF_A[4], GRF_B[1], GRF_A[1]\n"
            "MAD GRF_A[5], GRF_A[1], GRF_B[1], SRF_A[1]\nMAD GRF_A[6], GRF_B[1], GRF_A[1], SRF_A[1]\n"
            "MAC GRF_B[2], GRF_A[1], GRF_B[1]\nMAC GRF_B[3], GRF_B[1], GRF_B[1]")
    b = Bench(text + "\nEXIT\n")
    for v in vecs:
        b.load("GRF_A", 1, pack(v))           # the NaNs
        b.load("GRF_B", 1, pack(one))
        b.load("SRF_A", 1, 0x3C00)
        b.load("GRF_B", 2, pack(one))
        b.load("GRF_B", 3, pack(v))           # NaN accumulators
        b.run([(0, 0)] * 9)
        for f, i, what in [("GRF_A", 0, "ADD src0"), ("GRF_A", 2, "ADD src1"),
                           ("GRF_A", 3, "MUL src0"), ("GRF_A", 4, "MUL src1"),
                           ("GRF_A", 5, "MAD product src0"), ("GRF_A", 6, "MAD product src1"),
                           ("GRF_B", 2, "MAC product"), ("GRF_B", 3, "MAC accumulator")]:
            check(unpack(b.read(f, i)), canon, what)
    # The addend: one NaN per instruction (an SRF value).
    b = Bench("MAD GRF_A[0], GRF_A[1], GRF_B[1], SRF_A[1]\nEXIT\n")
    b.load("GRF_A", 1, pack(one))
    b.load("GRF_B", 1, pack(one))
    for p in NANS:
        b.load("SRF_A", 1, int(p))
        b.run([(0, 0)] * 2)
        check(unpack(b.read("GRF_A", 0)), canon, f"MAD addend 0x{int(p):04X}")
    # Invalid operations.
    a = np.array([0x0000, 0x8000, 0x7C00, 0xFC00] * 4, dtype=np.uint16)
    c = np.array([0x7C00, 0xFC00, 0x0000, 0x8000] * 4, dtype=np.uint16)
    inf = np.array([0x7C00, 0xFC00, 0x7C00, 0xFC00] * 4, dtype=np.uint16)
    ninf = inf ^ 0x8000
    bn = run_alu("MUL GRF_A[0], GRF_A[1], GRF_B[1]\nADD GRF_A[2], GRF_A[3], GRF_B[3]",
                 {("GRF_A", 1): pack(a), ("GRF_B", 1): pack(c), ("GRF_A", 3): pack(inf),
                  ("GRF_B", 3): pack(ninf)}, triggers=3)
    check(unpack(bn.read("GRF_A", 0)), canon, "0 x Inf")
    check(unpack(bn.read("GRF_A", 2)), canon, "Inf - Inf")
    assert len(NANS) == 2046 and nan_cols.size == 2046


def test_oracle_independent():
    """np_oracle.py imports NumPy and nothing else (plan, item 6)."""
    tree = ast.parse((Path(__file__).parent / "np_oracle.py").read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0] if node.level == 0 else ".")
    assert names == {"numpy"}, names
