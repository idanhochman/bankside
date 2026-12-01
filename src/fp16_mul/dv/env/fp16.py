"""binary16 helpers and the fp16_mul oracle. Owner: DV.

Written from the spec alone (src/fp16_mul/doc/README.md) and the testplan
(src/fp16_mul/dv/README.md, "The oracle"). Every function takes and returns
NumPy arrays of uint16 bit patterns, so a whole stimulus set is one call.

- `oracle(a, b)`: the expected `p`, NumPy float16 rounded once, with every
  NaN replaced by 0x7E00 ([FMUL-8], [TOP-FP-6]), and NumPy's raw bits.
- `classify(x)`: the operand or result class of [FMUL-4].
- `exact_tie(a, b)`: whether the exact product is a rounding tie, computed on
  integers, independently of NumPy (used to build and to count ties).
- `fmul5_class(a, b)`: the result's class and sign straight from the [FMUL-5]
  and [FMUL-6] tables, independently of NumPy.
"""
import numpy as np

CANON_NAN = 0x7E00           # [FMUL-8]
OVERFLOW = 65520.0           # [FMUL-7]: |v| >= 65520 rounds to Inf

ZERO, SUBNORMAL, NORMAL, INF, NAN = range(5)
CLASS_NAMES = ["zero", "subnormal", "normal", "Inf", "NaN"]


def u16(x):
    """Any int or sequence of ints as a contiguous uint16 array."""
    return np.ascontiguousarray(np.asarray(x, dtype=np.int64) & 0xFFFF, dtype=np.uint16)


def fields(x):
    x = u16(x).astype(np.int64)
    return x >> 15, (x >> 10) & 0x1F, x & 0x3FF


def classify(x):
    """[FMUL-4]: zero, subnormal, normal, Inf or NaN, by the bits alone."""
    _, e, m = fields(x)
    return np.select([(e == 0) & (m == 0), e == 0, e < 31, m == 0],
                     [ZERO, SUBNORMAL, NORMAL, INF], NAN).astype(np.int64)


def is_nan(x):
    return classify(x) == NAN


def numpy_product(a, b):
    """NumPy's float16 product, raw bits: formed in float32, rounded once."""
    with np.errstate(all="ignore"):
        return (u16(a).view(np.float16) * u16(b).view(np.float16)).view(np.uint16)


def oracle(a, b):
    """Return (expected, raw): raw is NumPy's bits, expected has NaN -> 0x7E00."""
    raw = numpy_product(a, b)
    expected = np.where(is_nan(raw), np.uint16(CANON_NAN), raw).astype(np.uint16)
    return expected, raw


def value(x):
    """The exact value of each finite pattern, as float64 (exact for binary16)."""
    return u16(x).view(np.float16).astype(np.float64)


def exact_product(a, b):
    """The exact real product as float64. Exact: two 11-bit significands give
    22 bits, and the exponent stays within 2^-48 .. 2^32. NaN where the
    product has none (0 x Inf, a NaN operand)."""
    with np.errstate(invalid="ignore"):
        return value(a) * value(b)


def exact_tie(a, b):
    """Return (tie, odd_below) for each pair, on integers alone.

    tie: both operands finite non-zero and the exact product lies exactly
    half way between two neighbouring binary16 values of the [FMUL-7] scale
    (spacing 2^-24 below 2^-14, 2^(E-10) in [2^E, 2^(E+1))). The product
    65520, half way between 65504 and 2^16, counts as a tie.
    odd_below: the lower neighbour's m is odd (so the tie rounds up).
    """
    _, ea, ma = fields(a)
    _, eb, mb = fields(b)
    finite_nz = (ea < 31) & (eb < 31) & ((ea | ma) != 0) & ((eb | mb) != 0)
    Ma = ma + np.where(ea != 0, 1024, 0)
    Mb = mb + np.where(eb != 0, 1024, 0)
    base = np.maximum(ea, 1) + np.maximum(eb, 1) - 30 - 20     # P * 2^base
    P = Ma * Mb
    _, bitlen = np.frexp(np.maximum(P, 1).astype(np.float64))  # P < 2^22: exact
    t = base + bitlen.astype(np.int64) - 1                     # weight of P's top bit
    k = np.maximum(t, -14) - 10                                # the quantum 2^k
    d = np.clip(k - base, 0, 40)                               # bits below the quantum
    half = np.where(d > 0, np.left_shift(1, np.maximum(d - 1, 0)), 0)
    rem = P & (np.left_shift(1, d) - 1)
    small = np.abs(exact_product(a, b)) <= OVERFLOW            # up to the 65520 tie
    tie = finite_nz & (d > 0) & (rem == half) & small
    odd_below = tie & ((np.right_shift(P, d) & 1) == 1)
    return tie, odd_below


def fmul5_class(a, b):
    """[FMUL-5] and [FMUL-6], coded from the tables, with no arithmetic.

    Returns (cls, sign): cls is ZERO, INF or NAN where the table fixes it, and
    -1 where both operands are finite non-zero ([FMUL-7] decides; any class
    but NaN). sign is a[15] XOR b[15], and 0 for a NaN.
    """
    ca, cb = classify(a), classify(b)
    sa, _, _ = fields(a)
    sb, _, _ = fields(b)
    finite_a = (ca == SUBNORMAL) | (ca == NORMAL)
    finite_b = (cb == SUBNORMAL) | (cb == NORMAL)
    cls = np.select(
        [(ca == NAN) | (cb == NAN),
         ((ca == ZERO) & (cb == INF)) | ((ca == INF) & (cb == ZERO)),
         (ca == ZERO) | (cb == ZERO),
         (ca == INF) | (cb == INF),
         finite_a & finite_b],
        [NAN, NAN, ZERO, INF, -1])
    sign = np.where(cls == NAN, 0, sa ^ sb)
    return cls.astype(np.int64), sign.astype(np.int64)


def class_counts(x):
    """{class name: count} over the patterns in x, for the non-empty classes."""
    c = np.bincount(classify(x), minlength=5)
    return {CLASS_NAMES[i]: int(n) for i, n in enumerate(c) if n}


def compare(a, b, p):
    """The testplan's comparison ("The NaN comparison"): p must equal the
    oracle's expected bits exactly, NaN as 0x7E00. Returns (bad, expected, raw)
    with bad a boolean mask of the failing pairs."""
    expected, raw = oracle(a, b)
    bad = u16(p) != expected
    return bad, expected, raw
