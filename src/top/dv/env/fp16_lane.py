"""The FP16 lane operations of the reference model. Owner: DV.

Written from the theory of operation's "FP16 arithmetic" and "ReLU"
sections ([TOP-FP-1] to [TOP-FP-9]), as the system testplan's "Reference
model" says: NumPy `float16`, one rounding per operation ([TOP-FP-3]), every
NaN result replaced by 0x7E00 ([TOP-FP-6]); data movement copies bits
([TOP-FP-9]); ReLU by the sign bit alone ([TOP-FP-8]).

Every function takes and returns NumPy uint16 arrays of bit patterns (any
shape, usually 16 lanes), so values never pass through a Python float.
A 256-bit value (a GRF entry, a bank column) is a Python int; lane l is
bits 16l + 15 to 16l ([TOP-ISA-29]); `lanes()` and `pack()` convert.
"""
import numpy as np

LANES = 16                   # [TOP-ARCH-2]
CANON_NAN = 0x7E00           # [TOP-FP-6]
SIGN = 0x8000


def u16(x):
    return np.ascontiguousarray(np.asarray(x, dtype=np.int64) & 0xFFFF, dtype=np.uint16)


def lanes(v):
    """A 256-bit int as 16 uint16 lanes, lane l = bits 16l + 15 to 16l."""
    return np.frombuffer(int(v).to_bytes(2 * LANES, "little"), dtype="<u2").astype(np.uint16)


def pack(x):
    """16 uint16 lanes as a 256-bit int, lane l at bits 16l + 15 to 16l."""
    x = u16(x)
    if x.shape != (LANES,):
        raise ValueError(f"pack needs {LANES} lanes, got shape {x.shape}")
    return int.from_bytes(x.astype("<u2").tobytes(), "little")


def broadcast(s):
    """An SRF value (16 bits) on all 16 lanes ([TOP-ISA-11])."""
    return np.full(LANES, int(s) & 0xFFFF, dtype=np.uint16)


def _canon(raw):
    """[TOP-FP-6]: a NaN result is exactly 0x7E00 (exponent all ones and a
    non-zero significand), anything else unchanged."""
    raw = u16(raw)
    nan = ((raw & 0x7C00) == 0x7C00) & ((raw & 0x03FF) != 0)
    return np.where(nan, np.uint16(CANON_NAN), raw).astype(np.uint16)


def _f(x):
    return u16(x).view(np.float16)


def add(a, b):
    """a + b, correctly rounded, RNE ([TOP-FP-2]); NaN as 0x7E00."""
    with np.errstate(all="ignore"):
        return _canon((_f(a) + _f(b)).view(np.uint16))


def mul(a, b):
    """a × b, correctly rounded, RNE ([TOP-FP-2]); NaN as 0x7E00."""
    with np.errstate(all="ignore"):
        return _canon((_f(a) * _f(b)).view(np.uint16))


def mad(a, b, c):
    """round(round(a × b) + c): two roundings ([TOP-FP-3])."""
    return add(mul(a, b), c)


def mac(acc, a, b):
    """round(acc + round(a × b)): two roundings ([TOP-FP-3])."""
    return add(acc, mul(a, b))


def relu(x):
    """[TOP-FP-8]: +0 where the sign bit is 1, the bits unchanged where it
    is 0. The exponent and significand are not looked at."""
    x = u16(x)
    return np.where((x & SIGN) != 0, np.uint16(0), x).astype(np.uint16)
