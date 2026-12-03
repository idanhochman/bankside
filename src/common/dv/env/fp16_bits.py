"""binary16 bit patterns and the NaN rule, shared by the fp16 units. Owner: DV.

Written from the top spec's FP16 rules ([TOP-FP-1], [TOP-FP-6]) and the
operand classes the units share ([FMUL-4], [FADD-4]). Every function takes
and returns NumPy arrays of uint16 bit patterns, so a whole stimulus set is
one call. No unit's arithmetic is here: each unit's oracle is in its own
`dv/env/`.

- `classify(x)`: zero, subnormal, normal, Inf or NaN, by the bits alone.
- `nan_rule(raw)`: an oracle's raw bits with every NaN replaced by 0x7E00
  (the units' testplans, "The NaN comparison").
"""
import numpy as np

CANON_NAN = 0x7E00           # [TOP-FP-6], [FMUL-8], [FADD-8]

ZERO, SUBNORMAL, NORMAL, INF, NAN = range(5)
CLASS_NAMES = ["zero", "subnormal", "normal", "Inf", "NaN"]


def u16(x):
    """Any int or sequence of ints as a contiguous uint16 array."""
    return np.ascontiguousarray(np.asarray(x, dtype=np.int64) & 0xFFFF, dtype=np.uint16)


def fields(x):
    """(sign, e, m) as int64 arrays: bit 15, bits 14 to 10, bits 9 to 0."""
    x = u16(x).astype(np.int64)
    return x >> 15, (x >> 10) & 0x1F, x & 0x3FF


def classify(x):
    """Zero, subnormal, normal, Inf or NaN, by the bits alone."""
    _, e, m = fields(x)
    return np.select([(e == 0) & (m == 0), e == 0, e < 31, m == 0],
                     [ZERO, SUBNORMAL, NORMAL, INF], NAN).astype(np.int64)


def is_nan(x):
    return classify(x) == NAN


def value(x):
    """The exact value of each finite pattern, as float64 (exact for binary16)."""
    return u16(x).view(np.float16).astype(np.float64)


def class_counts(x):
    """{class name: count} over the patterns in x, for the non-empty classes."""
    c = np.bincount(classify(x), minlength=5)
    return {CLASS_NAMES[i]: int(n) for i, n in enumerate(c) if n}


def nan_rule(raw):
    """The expected bits from an oracle's raw bits: a NaN as exactly 0x7E00,
    anything else unchanged."""
    return np.where(is_nan(raw), np.uint16(CANON_NAN), u16(raw)).astype(np.uint16)
