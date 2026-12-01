"""Stimulus sets for fp16_mul, as the testplan lists them. Owner: DV.

Each builder returns (a, b), two uint16 arrays of the same length: one entry
per ordered pair, one vector each. The structured sets C1 to C5 are the
spec's check table (src/fp16_mul/doc/README.md, "How the cases are checked");
selfcheck.py checks their pair and class counts against fmul_check.out.

Builders of deterministic sets take no seed. The tests shuffle the order (and
the lanes on the wide target) with the run's seed.
"""
import numpy as np

from fp16 import (NAN, classify, exact_product, exact_tie, u16, value)

# The spec's 13 special operands (C1).
SPECIALS = [0x0000, 0x8000, 0x7C00, 0xFC00,
            0x7C01, 0x7D55, 0x7DFF, 0x7E00, 0x7FFF,
            0xFC01, 0xFDFF, 0xFE00, 0xFFFF]
# C2's 12 values of m.
EDGE_M = [0x000, 0x001, 0x002, 0x0AA, 0x155, 0x1FF, 0x200, 0x2AA, 0x300,
          0x3FD, 0x3FE, 0x3FF]
# [FMUL-7]'s three bounds: overflow, the smallest normal, the 2^-25 tie.
BOUNDS = [65520.0, 2.0 ** -14, 2.0 ** -25]

ALL = np.arange(0x10000, dtype=np.int64)
POS_FINITE = np.arange(0x0001, 0x7C00, dtype=np.int64)      # ascending in value


def _pairs(a, b):
    return u16(a), u16(b)


def _grid(xs, ys):
    """Every (x, y) with x from xs and y from ys."""
    xs, ys = np.asarray(xs, dtype=np.int64), np.asarray(ys, dtype=np.int64)
    return np.repeat(xs, len(ys)), np.tile(ys, len(xs))


# ------------------------------------------------------------- the spec's sets

def c1_specials():
    """C1: each special operand against all 65536 patterns, in both orders."""
    s, y = _grid(SPECIALS, ALL)
    return _pairs(np.concatenate([s, y]), np.concatenate([y, s]))


def c2_exponent_grid():
    """C2: every pair of exponent fields 0..30, each with the 12 edge m,
    with equal signs (+, +) and opposite signs (-, +)."""
    ops = np.array([(e << 10) | m for e in range(31) for m in EDGE_M], dtype=np.int64)
    a, b = _grid(ops, ops)
    return _pairs(np.concatenate([a, a | 0x8000]), np.concatenate([b, b]))


def c3_subnormals():
    """C3: every subnormal against m in {0, 0x155, 0x3FF} at every exponent
    field 0..30; positive with positive, and negative with negative."""
    sub = np.arange(1, 0x400, dtype=np.int64)
    other = np.array([(e << 10) | m for e in range(31) for m in (0x000, 0x155, 0x3FF)],
                     dtype=np.int64)
    a, b = _grid(sub, other)
    return _pairs(np.concatenate([a, a | 0x8000]), np.concatenate([b, b | 0x8000]))


def floor_pattern(a, target):
    """For each positive finite a, the largest positive finite pattern b with
    value(b) * value(a) <= target, or 0 if there is none. Exact: the first
    guess from target / a is corrected on exact products."""
    va = value(a)
    vals = value(POS_FINITE)
    idx = np.searchsorted(vals, target / va, side="right") - 1
    for _ in range(2):
        up = (idx + 1 < len(vals)) & (vals[np.minimum(idx + 1, len(vals) - 1)] * va <= target)
        idx = np.where(up, idx + 1, idx)
        down = (idx >= 0) & (vals[np.maximum(idx, 0)] * va > target)
        idx = np.where(down, idx - 1, idx)
    return idx + 1                   # POS_FINITE[i] is pattern i + 1; none -> 0


def nearest_patterns(a, target):
    """For each positive finite a, the patterns b0-1 .. b0+2, where b0 is the
    largest positive finite pattern with value(b0) * value(a) <= target (0 if
    none), kept where they are positive finite. Exact: the comparison is made
    on exact products, not on target / a."""
    a = np.asarray(a, dtype=np.int64)
    b0 = floor_pattern(a, target)
    aa = np.repeat(a, 4)
    bb = (b0[:, None] + np.arange(-1, 3)[None, :]).ravel()
    keep = (bb >= 0x0001) & (bb <= 0x7BFF)
    return aa[keep], bb[keep]


def c4_bounds():
    """C4: every positive finite non-zero a, with the 4 patterns of b nearest
    65520/a, 2^-14/a and 2^-25/a, where finite and non-zero."""
    parts = [nearest_patterns(POS_FINITE, t) for t in BOUNDS]
    # Ordered a by a, each a's three bounds in turn, as the spec lists them.
    a = np.concatenate([p[0] for p in parts])
    b = np.concatenate([p[1] for p in parts])
    order = np.argsort(a, kind="stable")
    return _pairs(a[order], b[order])


def c5_ties():
    """C5: every exact tie among the 2^20 pairs of operands in [1, 2).
    Returns (a, b, odd_below)."""
    ops = np.arange(0x3C00, 0x4000, dtype=np.int64)
    a, b = _grid(ops, ops)
    tie, odd = exact_tie(a, b)
    return u16(a[tie]), u16(b[tie]), odd[tie]


# ---------------------------------------------------------- the testplan's sets

# test_class_matrix: 13 operands, each with both signs.
MATRIX_OPS = [0x0000, 0x0001, 0x0155, 0x03FF, 0x0400, 0x3C00, 0x3E00, 0x7BFF,
              0x7C00, 0x7C01, 0x7DFF, 0x7E00, 0x7FFF]


def class_matrix():
    ops = MATRIX_OPS + [x | 0x8000 for x in MATRIX_OPS]
    return _pairs(*_grid(ops, ops))


def subnormal_range_ties():
    """x * 0x3800 (0.5) for every odd m, x subnormal or in [2^-14, 2^-13),
    with both signs of x: 1024 ties, 2048 pairs."""
    odd = np.arange(1, 0x400, 2, dtype=np.int64)
    x = np.concatenate([odd, 0x0400 | odd])
    x = np.concatenate([x, x | 0x8000])
    return _pairs(x, np.full(len(x), 0x3800))


def pairs_with_product(target):
    """Every positive finite pair whose exact product is exactly target."""
    a = POS_FINITE
    vb = target / value(a)
    with np.errstate(all="ignore"):
        b = vb.astype(np.float16).view(np.uint16).astype(np.int64)
    ok = (b >= 0x0001) & (b <= 0x7BFF)
    a, b = a[ok], b[ok]
    exact = exact_product(a, b) == target
    return a[exact], b[exact]


def four_signs(a, b):
    a, b = np.asarray(a, dtype=np.int64), np.asarray(b, dtype=np.int64)
    return (np.concatenate([a, a | 0x8000, a, a | 0x8000]),
            np.concatenate([b, b, b | 0x8000, b | 0x8000]))


def bound_ties():
    """Every pair with exact product 65520 or 2^-25, each with 4 sign
    combinations. Returns (a, b, n65520, n2m25) with the positive counts."""
    a1, b1 = pairs_with_product(65520.0)
    a2, b2 = pairs_with_product(2.0 ** -25)
    a, b = four_signs(np.concatenate([a1, a2]), np.concatenate([b1, b2]))
    return u16(a), u16(b), len(a1), len(a2)


def ties():
    """test_ties: C5, the subnormal-range ties and the bound ties."""
    a5, b5, _ = c5_ties()
    as_, bs = subnormal_range_ties()
    ab, bb, _, _ = bound_ties()
    return _pairs(np.concatenate([a5, as_, ab]), np.concatenate([b5, bs, bb]))


def nan_patterns():
    """Every NaN pattern: 2046 (both signs, every payload, quiet and signalling)."""
    x = ALL[classify(ALL) == NAN]
    return x


NAN_PARTNERS = [0x0000, 0x0001, 0x0155, 0x03FF, 0x0400, 0x3C00, 0x7BFF, 0x7C00]


def nan_classes():
    """test_nan_classes: every NaN against 16 non-NaN operands in both orders,
    and every NaN against every NaN."""
    nans = nan_patterns()
    partners = NAN_PARTNERS + [x | 0x8000 for x in NAN_PARTNERS]
    n, q = _grid(nans, partners)
    x, y = _grid(nans, nans)
    return _pairs(np.concatenate([n, q, x]), np.concatenate([q, n, y]))


# test_no_state: the predecessors applied before each worked-case pair.
PREDECESSORS = [
    (0x7C01, 0x3C00),   # an sNaN operand
    (0xFFFF, 0xFFFF),   # two NaNs, every bit set
    (0x0000, 0x7C00),   # 0 x Inf, invalid
    (0x7C00, 0x3C00),   # +Inf
    (0xFC00, 0x3C00),   # -Inf
    (0x0000, 0x0000),   # +0, every bit clear
    (0x8000, 0x3C00),   # -0
    (0x7BFF, 0x7BFF),   # 65504^2, the largest product, overflows
    (0x0001, 0x0001),   # the smallest product, underflows
    (0x8001, 0x0001),   # underflow to -0
    (0x3C01, 0x3E00),   # a tie, rounds up to even
    (0x5FE0, 0x5810),   # exactly 65520, the tie to Inf
    (0x03FF, 0x3C01),   # rounds up to the smallest normal
    (0xAAAA, 0x5555),   # alternating bits
    (0x3C00, 0x3C00),   # 1 x 1
    None,               # the pair itself
]


# ------------------------------------------------------------ the random draws

# test_sweep's draw weights (testplan, "Sweeps").
DRAWS = ["uniform", "normal", "subnormal", "edge", "zero", "inf", "nan"]
WEIGHTS = [0.20, 0.40, 0.15, 0.10, 0.05, 0.05, 0.05]
CONSTRUCTED = 0.20       # share of pairs replaced by a constructed pair
CONSTRUCTED_TIES = 0.5   # of those, the share that are ties (the rest: bounds)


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


_TIE_POOL = None


def _tie_pool():
    global _TIE_POOL
    if _TIE_POOL is None:
        a, b = ties()
        _TIE_POOL = (a.astype(np.int64), b.astype(np.int64))
    return _TIE_POOL


def constructed_bounds(rng, n):
    """A random finite non-zero a, with one of the 4 patterns nearest one of
    [FMUL-7]'s bounds / |a|; random signs on both."""
    a = rng.integers(0x0001, 0x7C00, n)
    t = np.asarray(BOUNDS)[rng.integers(0, 3, n)]
    out_b = np.zeros(n, dtype=np.int64)
    pick = rng.integers(0, 4, n)
    for bound in BOUNDS:
        sel = t == bound
        if not sel.any():
            continue
        b = floor_pattern(a[sel], bound) + pick[sel] - 1
        out_b[sel] = np.clip(b, 0x0001, 0x7BFF)
    a |= rng.integers(0, 2, n) << 15
    out_b |= rng.integers(0, 2, n) << 15
    return a, out_b


def constructed_ties(rng, n):
    """A tie from test_ties' families, with a's exponent moved by a random
    amount where a stays normal and the product stays a tie; random signs."""
    pa, pb = _tie_pool()
    i = rng.integers(0, len(pa), n)
    a, b = pa[i] & 0x7FFF, pb[i] & 0x7FFF
    e = (a >> 10) & 0x1F
    moved_e = e + rng.integers(-15, 16, n)
    moved = (a & ~0x7C00) | (np.clip(moved_e, 1, 30) << 10)
    ok = (e >= 1) & (moved_e >= 1) & (moved_e <= 30)
    ok &= exact_tie(moved, b)[0]
    a = np.where(ok, moved, a)
    a |= rng.integers(0, 2, n) << 15
    b |= rng.integers(0, 2, n) << 15
    return a, b


def sweep_pairs(rng, n):
    """test_sweep's and test_swapped's draws: n weighted random pairs."""
    a, b = draw_operands(rng, n), draw_operands(rng, n)
    built = rng.random(n) < CONSTRUCTED
    as_tie = rng.random(n) < CONSTRUCTED_TIES
    for sel, fn in ((built & as_tie, constructed_ties), (built & ~as_tie, constructed_bounds)):
        k = int(sel.sum())
        if k:
            ca, cb = fn(rng, k)
            a[sel], b[sel] = ca, cb
    return u16(a), u16(b)


# The sweep's own stimulus check (testplan, "Sweeps").
MIN_CLASS_SHARE = 0.01
MIN_TIE_SHARE = 0.005


def sweep_shares(a, b, expected):
    """The shares the sweep's self-check bounds: each of the five result
    classes, each sign of the four non-NaN classes, and exact ties.
    Returns [(name, share, minimum)]."""
    n = len(a)
    cls = classify(expected)
    sign = u16(expected).astype(np.int64) >> 15
    out = []
    for c, name in enumerate(["zero", "subnormal", "normal", "Inf", "NaN"]):
        out.append((name, float(np.mean(cls == c)), MIN_CLASS_SHARE))
        if c != NAN:
            for s, sname in ((0, "+"), (1, "-")):
                share = float(np.sum((cls == c) & (sign == s))) / n
                out.append((sname + name, share, MIN_CLASS_SHARE))
    out.append(("exact tie", float(np.mean(exact_tie(a, b)[0])), MIN_TIE_SHARE))
    return out
