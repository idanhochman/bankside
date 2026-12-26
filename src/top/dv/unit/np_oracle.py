"""The NumPy oracle for the model's unit tests. Owner: DV.

Plan: src/top/dv/unit_testplan.md, 'What "against plain NumPy maths"
means'. It imports NumPy and nothing else, not env/ and not fp16_bits.py
(`test_oracle_independent` checks), so a mistake in the model's own FP16
code can't reach the expected values. Every function takes and returns
uint16 bit patterns, per lane:

- one rounding per operation ([TOP-FP-3]): each `+` and `*` is its own
  NumPy float16 operation, on float16 arrays, never on Python floats and
  never in a wider type;
- NaN as 0x7E00 ([TOP-FP-6]), applied to the oracle's result, never
  NumPy's own NaN bits;
- ReLU by the sign bit ([TOP-FP-8]): np.where(np.signbit(x), 0, x), never
  np.maximum(x, 0).
"""
import numpy as np

CANON_NAN = 0x7E00


def h(bits):
    """uint16 bit patterns as float16 values (the same bytes)."""
    return np.asarray(bits, dtype=np.uint16).view(np.float16)


def bits(x):
    return np.asarray(x, dtype=np.float16).view(np.uint16)


def canon(x):
    """A float16 result as bits, every NaN replaced by 0x7E00."""
    x = np.asarray(x, dtype=np.float16)
    return np.where(np.isnan(x), np.uint16(CANON_NAN), x.view(np.uint16)).astype(np.uint16)


def add(a, b):
    with np.errstate(all="ignore"):
        return canon(h(a) + h(b))


def mul(a, b):
    with np.errstate(all="ignore"):
        return canon(h(a) * h(b))


def mad(a, b, c):
    """(a * b) + c: the product a float16 array first."""
    with np.errstate(all="ignore"):
        p = h(a) * h(b)
        return canon(p + h(c))


def mac_chain(acc, pairs):
    """acc + (a * b) for each (a, b) in program order, each product and
    each sum its own float16 operation."""
    with np.errstate(all="ignore"):
        s = h(acc).copy()
        for a, b in pairs:
            p = h(a) * h(b)
            s = s + p
        return canon(s)


def relu(x):
    x = h(x)
    return np.where(np.signbit(x), np.float16(0), x).view(np.uint16).astype(np.uint16)
