"""Stimulus sets for fp16_add, as the testplan lists them. Owner: DV.

Each builder returns (a, b), two uint16 arrays of the same length: one entry
per ordered pair, one vector each. The structured sets C1 to C5 and C7 are
the spec's check table (src/fp16_add/doc/README.md, "How the cases are
checked"), built from that table's text and the set definitions of
doc/examples/fadd_check.py (read, not imported); selfcheck.py checks their
counts against fadd_check.out. The other sets are the testplan's own; their
counts are recomputed and asserted in selfcheck.py and in the tests.

Builders of deterministic sets take no seed. The tests shuffle the order (and
the lanes on the wide target) with the run's seed.
"""
import numpy as np

from fadd import (NAN, NORMAL, model, u16, value)
from fp16_bits import classify

# The spec's 13 special operands (C1).
SPECIALS = [0x0000, 0x8000, 0x7C00, 0xFC00,
            0x7C01, 0x7D55, 0x7DFF, 0x7E00, 0x7FFF,
            0xFC01, 0xFDFF, 0xFE00, 0xFFFF]
# C2's 12 values of m.
EDGE_M = [0x000, 0x001, 0x002, 0x0AA, 0x155, 0x1FF, 0x200, 0x2AA, 0x300,
          0x3FD, 0x3FE, 0x3FF]

ALL = np.arange(0x10000, dtype=np.int64)
POS_FINITE = np.arange(0x0000, 0x7C00, dtype=np.int64)     # ascending in value
SIGN = 0x8000


def _pairs(a, b):
    return u16(a), u16(b)


def _grid(xs, ys):
    """Every (x, y) with x from xs and y from ys."""
    xs, ys = np.asarray(xs, dtype=np.int64), np.asarray(ys, dtype=np.int64)
    return np.repeat(xs, len(ys)), np.tile(ys, len(xs))


def _cat(*pairs):
    return _pairs(np.concatenate([p[0] for p in pairs]),
                  np.concatenate([p[1] for p in pairs]))


# ------------------------------------------------------------- the spec's sets

def c1_specials():
    """C1: each special operand against all 65536 patterns: first every
    (special, y), then every (y, special), in the same order."""
    s, y = _grid(SPECIALS, ALL)
    return _pairs(np.concatenate([s, y]), np.concatenate([y, s]))


def c2_exponent_grid():
    """C2: every pair of exponent fields 0..30, each with the 12 edge m,
    with equal signs (+, +) and opposite signs (-, +)."""
    ops = np.array([(e << 10) | m for e in range(31) for m in EDGE_M], dtype=np.int64)
    a, b = _grid(ops, ops)
    return _pairs(np.concatenate([a, a | SIGN]), np.concatenate([b, b]))


def c3_subnormals():
    """C3: every subnormal m, as +m and as -m, against m in {0, 0x155, 0x3FF}
    at every exponent field 0..30, positive."""
    sub = np.arange(1, 0x400, dtype=np.int64)
    other = np.array([(e << 10) | m for e in range(31) for m in (0x000, 0x155, 0x3FF)],
                     dtype=np.int64)
    a, b = _grid(sub, other)
    return _pairs(np.concatenate([a, a | SIGN]), np.concatenate([b, b]))


def f16_floor(t):
    """For each t > 0 (float64, exact), the largest positive finite pattern
    whose value is <= t, or -1 if there is none."""
    vals = value(POS_FINITE)
    return np.searchsorted(vals, t, side="right") - 1    # POS_FINITE[i] is pattern i


def c4_bounds():
    """C4: every positive finite a (0x0000 .. 0x7BFF), with the 4 patterns of
    b from b0 - 1 to b0 + 2, b0 the largest pattern <= 65520 - a, where
    0 < 65520 - a <= 65504 (the overflow bound); and the 5 patterns from
    a - 2 to a + 2, negated (cancellation, x + (-x) included). Every b is
    kept where it is 0x0000 .. 0x7BFF before the sign."""
    a = POS_FINITE
    t = 65520.0 - value(a)
    has = (t > 0) & (t <= 65504.0)
    b0 = f16_floor(np.where(has, t, 1.0))
    ao = np.repeat(a, 4)
    bo = (b0[:, None] + np.arange(-1, 3)[None, :]).ravel()
    keep = np.repeat(has, 4) & (bo >= 0x0000) & (bo <= 0x7BFF)
    ac = np.repeat(a, 5)
    bc = (a[:, None] + np.arange(-2, 3)[None, :]).ravel()
    keepc = (bc >= 0x0000) & (bc <= 0x7BFF)
    # Ordered by a: each a's overflow pairs, then its cancellation pairs.
    aa = np.concatenate([ao[keep], ac[keepc]])
    bb = np.concatenate([bo[keep], bc[keepc] | SIGN])
    order = np.argsort(aa, kind="stable")
    return _pairs(aa[order], bb[order])


C5_A = np.arange(0x3C00, 0x4000, dtype=np.int64)              # a in [1, 2)
C5_B = np.arange(4 << 10, 15 << 10, dtype=np.int64)            # b in [2^-11, 1)


def tie_scan(a_ops, b_ops, chunk=1 << 20):
    """Every exact tie among the pairs (x, y), x in a_ops and y in b_ops, by
    the reference model. Returns (a, b, up), up: rounds away from zero."""
    out_a, out_b, out_up = [], [], []
    b_ops = np.asarray(b_ops, dtype=np.int64)
    step = max(1, chunk // len(b_ops))
    for lo in range(0, len(a_ops), step):
        a, b = _grid(a_ops[lo:lo + step], b_ops)
        r = model(a, b)
        out_a.append(a[r.tie])
        out_b.append(b[r.tie])
        out_up.append(r.up[r.tie])
    return (u16(np.concatenate(out_a)), u16(np.concatenate(out_b)),
            np.concatenate(out_up))


def c5_ties():
    """C5: every exact tie of an a in [1, 2) and a b in [2^-11, 1), both
    positive. Returns (a, b, up)."""
    return tie_scan(C5_A, C5_B)


# C7: the pairs near the bounds of the double-rounding proof.
C7_M = [0x000, 0x001, 0x200, 0x3FF]


def c7_double_rounding():
    """C7: a of exponent field 14..30 (2^-1 .. 2^15) with m in C7_M, against
    every b 13, 14 and 15 binades below (any m; a field below 1 gives the
    subnormal or zero with that m), as +b and as -b."""
    a_out, b_out = [], []
    mb = np.arange(0x400, dtype=np.int64)
    for ea in range(14, 31):
        for ma in C7_M:
            a = (ea << 10) | ma
            for k in (13, 14, 15):
                eb = ea - k
                b = (eb << 10) | mb if eb >= 1 else mb
                bb = np.stack([b, b | SIGN], axis=1).ravel()   # +b, -b in turn
                a_out.append(np.full(len(bb), a))
                b_out.append(bb)
    return _pairs(np.concatenate(a_out), np.concatenate(b_out))


# ---------------------------------------------------------- the testplan's sets

# test_class_matrix: 13 operands, each with both signs.
MATRIX_OPS = [0x0000, 0x0001, 0x0155, 0x03FF, 0x0400, 0x3C00, 0x3E00, 0x7BFF,
              0x7C00, 0x7C01, 0x7DFF, 0x7E00, 0x7FFF]


def class_matrix():
    ops = MATRIX_OPS + [x | SIGN for x in MATRIX_OPS]
    return _pairs(*_grid(ops, ops))


def zero_sums():
    """Every pair whose exact sum is zero: x + (-x) for every finite non-zero
    x of either sign, and the four pairs of +-0."""
    x = np.concatenate([np.arange(0x0001, 0x7C00), np.arange(0x8001, 0xFC00)])
    z = np.array([0x0000, 0x8000])
    za, zb = _grid(z, z)
    return _cat((x, x ^ SIGN), (za, zb))


def nonzero_subnormals():
    sub = np.arange(0x0001, 0x0400, dtype=np.int64)
    return np.concatenate([sub, sub | SIGN])


def subnormal_pairs():
    """Every ordered pair of non-zero subnormals, both signs (2046^2)."""
    s = nonzero_subnormals()
    return _pairs(*_grid(s, s))


def subnormals():
    """test_subnormals: C3, then every pair of non-zero subnormals."""
    return _cat(c3_subnormals(), subnormal_pairs())


def subnormal_exact(a, b):
    """For pairs of subnormals, the exact sum's bits, from the m alone: bits
    14 to 0 are |ma +- mb| and bit 15 its sign, or +0 when it is zero."""
    a, b = u16(a).astype(np.int64), u16(b).astype(np.int64)
    va = np.where(a & SIGN, -(a & 0x3FF), a & 0x3FF)
    vb = np.where(b & SIGN, -(b & 0x3FF), b & 0x3FF)
    t = va + vb
    return u16(np.where(t < 0, SIGN | -t, t))


def negated(pairs):
    a, b = pairs
    return u16(a ^ SIGN), u16(b ^ SIGN)


def c5_opposite_ties():
    """The C5 family with b negative: every exact tie of a in [1, 2) and a b
    in (-1, -2^-11]. Returns (a, b, up), up: away from zero."""
    return tie_scan(C5_A, C5_B | SIGN)


def lowest_binade_pairs():
    """Every a with exponent field 2 (2^-13 <= |a| < 2^-12), both signs, plus
    0x0001 or 0x8001: 4096 pairs."""
    a = np.arange(0x0800, 0x0C00, dtype=np.int64)
    return _pairs(*_grid(np.concatenate([a, a | SIGN]), [0x0001, 0x8001]))


def lowest_binade_ties():
    """The lowest_binade_pairs whose sum is an exact tie (the lowest binade
    that has ties: below 2^-13 every sum is exact). Returns (a, b, up)."""
    a, b = lowest_binade_pairs()
    r = model(a, b)
    return u16(a[r.tie]), u16(b[r.tie]), r.up[r.tie]


def ties():
    """test_ties: the four families, in order. Returns (a, b, up, family)
    with family 0 to 3: C5, C5 negated, C5 with b negative, lowest binade."""
    fams = [c5_ties()]
    a, b, up = fams[0]
    fams.append((a ^ SIGN, b ^ SIGN, up))
    fams.append(c5_opposite_ties())
    fams.append(lowest_binade_ties())
    fam = np.concatenate([np.full(len(f[0]), i) for i, f in enumerate(fams)])
    return (u16(np.concatenate([f[0] for f in fams])),
            u16(np.concatenate([f[1] for f in fams])),
            np.concatenate([f[2] for f in fams]), fam)


def bounds():
    """test_bounds: C4, then C4 with both operands negated."""
    return _cat(c4_bounds(), negated(c4_bounds()))


def nan_patterns():
    """Every NaN pattern: 2046 (both signs, every payload, quiet and signalling)."""
    return ALL[classify(ALL) == NAN]


NAN_PARTNERS = [0x0000, 0x0001, 0x0155, 0x03FF, 0x0400, 0x3C00, 0x7BFF, 0x7C00]


def nan_classes():
    """test_nan_classes: every NaN against 16 non-NaN operands in both
    orders, every NaN against every NaN, and the two Inf - Inf pairs."""
    nans = nan_patterns()
    partners = NAN_PARTNERS + [x | SIGN for x in NAN_PARTNERS]
    n, q = _grid(nans, partners)
    x, y = _grid(nans, nans)
    return _cat((n, q), (q, n), (x, y), ([0x7C00, 0xFC00], [0xFC00, 0x7C00]))


# test_no_state: the predecessors applied before each worked-case pair.
PREDECESSORS = [
    (0x7C01, 0x3C00),   # an sNaN operand
    (0xFFFF, 0xFFFF),   # two NaNs, every bit set
    (0x7C00, 0xFC00),   # Inf - Inf, invalid
    (0x7C00, 0x3C00),   # +Inf
    (0xFC00, 0x3C00),   # -Inf
    (0x8000, 0x8000),   # (-0) + (-0) = -0
    (0x0000, 0x8000),   # +0 + -0 = +0
    (0x7BFF, 0x7BFF),   # 65504 + 65504, overflows
    (0x3C01, 0x1000),   # the tie #5, rounds up to even
    (0x3C00, 0xBBFF),   # the cancellation #14
    (0x7BFF, 0x0001),   # the widest alignment #20
    (0x0400, 0x83FF),   # the smallest subnormal sum #22
    (0x7BFF, 0x4C00),   # exactly 65520, the tie to Inf #15
    (0x0000, 0x0000),   # every bit clear
    (0xAAAA, 0x5555),   # alternating bits
    None,               # the pair itself
]


# ------------------------------------------------------------ the random draws

# test_sweep's draw weights (testplan, "Sweeps"): the fp16_mul sweep's.
DRAWS = ["uniform", "normal", "subnormal", "edge", "zero", "inf", "nan"]
WEIGHTS = [0.20, 0.40, 0.15, 0.10, 0.05, 0.05, 0.05]
CONSTRUCTED = 0.25       # share of pairs replaced by a constructed pair, a quarter each


def draw_operands(rng, n):
    kind = rng.choice(len(DRAWS), size=n, p=WEIGHTS)
    sign = rng.integers(0, 2, n) << 15
    e_norm = rng.integers(1, 31, n)
    m_any = rng.integers(0, 0x400, n)
    m_nz = rng.integers(1, 0x400, n)
    e_edge = rng.integers(0, 31, n)
    m_edge = np.asarray(EDGE_M)[rng.integers(0, len(EDGE_M), n)]
    x = np.select(
        [kind == 0, kind == 1, kind == 2, kind == 3, kind == 4, kind == 5],
        [rng.integers(0, 0x10000, n),
         sign | (e_norm << 10) | m_any,
         sign | m_nz,
         sign | (e_edge << 10) | m_edge,
         sign,
         sign | 0x7C00],
        sign | 0x7C00 | m_nz)                                  # NaN
    return x.astype(np.int64)


def constructed_cancellation(rng, n):
    """A random finite a, and b one of the 5 patterns nearest -a (C4's
    cancellation, around a random a, given a random sign)."""
    a = rng.integers(0x0000, 0x7C00, n)
    b = np.clip(a + rng.integers(-2, 3, n), 0x0000, 0x7BFF) | SIGN
    flip = rng.integers(0, 2, n) << 15
    return a ^ flip, b ^ flip


# The smallest a with an overflow bound: 65520 - a <= 65504, a >= 16 (0x4C00).
OVERFLOW_A = 0x4C00


def constructed_overflow(rng, n):
    """A random finite a with an overflow bound (a >= 16), and b one of the
    4 patterns nearest 65520 - a (C4's), both given one random sign."""
    a = rng.integers(OVERFLOW_A, 0x7C00, n)
    b0 = f16_floor(65520.0 - value(a))
    b = np.clip(b0 + rng.integers(-1, 3, n), 0x0000, 0x7BFF)
    sign = rng.integers(0, 2, n) << 15
    return a | sign, b | sign


_TIE_POOL = None


def _tie_pool():
    """C5's same-sign and opposite-sign ties (positive a)."""
    global _TIE_POOL
    if _TIE_POOL is None:
        a1, b1, _ = c5_ties()
        a2, b2, _ = c5_opposite_ties()
        _TIE_POOL = (np.concatenate([a1, a2]).astype(np.int64),
                     np.concatenate([b1, b2]).astype(np.int64))
    return _TIE_POOL


def constructed_ties(rng, n):
    """A tie from C5's families (same or opposite signs), both operands moved
    by one random number of binades k where both stay normal, then given one
    random sign. Scaling both by 2^k keeps a tie a tie while the sum stays
    below the overflow bound; the reference model says which still are."""
    pa, pb = _tie_pool()
    i = rng.integers(0, len(pa), n)
    a, b = pa[i], pb[i]
    ea, eb = (a >> 10) & 0x1F, (b >> 10) & 0x1F
    lo, hi = 1 - np.minimum(ea, eb), 30 - np.maximum(ea, eb)
    k = lo + (rng.random(n) * (hi - lo + 1)).astype(np.int64)
    a = (a & ~0x7C00) | ((ea + k) << 10)
    b = (b & ~0x7C00) | ((eb + k) << 10)
    sign = rng.integers(0, 2, n) << 15
    return a ^ sign, b ^ sign


def constructed_sticky(rng, n):
    """A random finite non-zero a, and b with a random m, 11 to 15 binades
    below a (a field below 1 gives the subnormal or zero with that m), with
    random signs (C7's construction, around a random a)."""
    a = rng.integers(0x0001, 0x7C00, n)
    ea = np.maximum((a >> 10) & 0x1F, 1)
    eb = ea - rng.integers(11, 16, n)
    mb = rng.integers(0, 0x400, n)
    b = np.where(eb >= 1, (np.maximum(eb, 1) << 10) | mb, mb)
    return a | (rng.integers(0, 2, n) << 15), b | (rng.integers(0, 2, n) << 15)


CONSTRUCTIONS = [constructed_cancellation, constructed_overflow, constructed_ties,
                 constructed_sticky]


def sweep_pairs(rng, n):
    """test_sweep's and test_swapped's draws: n weighted random pairs."""
    a, b = draw_operands(rng, n), draw_operands(rng, n)
    built = rng.random(n) < CONSTRUCTED
    which = rng.integers(0, len(CONSTRUCTIONS), n)
    for i, fn in enumerate(CONSTRUCTIONS):
        sel = built & (which == i)
        k = int(sel.sum())
        if k:
            ca, cb = fn(rng, k)
            a[sel], b[sel] = ca, cb
    return u16(a), u16(b)


# The sweep's own stimulus floors (testplan, "Sweeps").
MIN_CLASS_SHARE = 0.01
MIN_NEG_ZERO_SHARE = 0.0002
MIN_TIE_SHARE = 0.005
MIN_INEXACT32_SHARE = 0.05


def sweep_shares(a, b, expected, tie, inexact32):
    """The shares the sweep's self-check bounds: each of the five result
    classes; each sign of subnormal, normal and Inf; +0 and -0; exact ties;
    inexact float32 sums. Returns [(name, share, minimum)]."""
    n = len(a)
    cls = classify(expected)
    sign = u16(expected).astype(np.int64) >> 15
    out = []
    for c, name in enumerate(["zero", "subnormal", "normal", "Inf", "NaN"]):
        out.append((name, float(np.mean(cls == c)), MIN_CLASS_SHARE))
    for c, name in ((0, "zero"), (1, "subnormal"), (2, "normal"), (3, "Inf")):
        for s, sname in ((0, "+"), (1, "-")):
            share = float(np.sum((cls == c) & (sign == s))) / n
            floor = MIN_NEG_ZERO_SHARE if (c, s) == (0, 1) else MIN_CLASS_SHARE
            out.append((sname + name, share, floor))
    out.append(("exact tie", float(np.mean(tie)), MIN_TIE_SHARE))
    out.append(("inexact float32 sum", float(np.mean(inexact32)), MIN_INEXACT32_SHARE))
    return out


def finite_mask(x):
    return classify(x) <= NORMAL
