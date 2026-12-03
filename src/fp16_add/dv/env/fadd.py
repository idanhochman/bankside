"""The fp16_add oracles: NumPy float16 and DV's integer reference model. Owner: DV.

Written from the spec alone (src/fp16_add/doc/README.md, [FADD-4] to
[FADD-8]) and the testplan (src/fp16_add/dv/README.md, "The oracle"). Every
function takes and returns NumPy arrays of uint16 bit patterns, so a whole
stimulus set is one call. The bit helpers and the NaN rule are shared with
fp16_mul (src/common/dv/env/fp16_bits.py).

- `numpy_sum(a, b)`: NumPy's float16 `+`, raw bits (it adds in float32 and
  rounds twice; the spec proves the second rounding harmless).
- `model(a, b)`: the bankside reference model, on integers alone, never
  float16: the exact sum in units of 2^-24, rounded once to nearest, ties to
  even m, |v| >= 65520 to Inf; the zero signs of [FADD-6]; every NaN 0x7E00.
  Also reports whether each sum is an exact tie, and which way it rounds.
- `oracle(a, b)`: both expected values (NumPy with the NaN rule, and the
  model) and NumPy's raw bits.
- `fadd5(a, b)`: the [FADD-5] table and the [FADD-6] signs coded directly,
  with no arithmetic, for the tests that check the table on its own.
- `f32_inexact(a, b)`: whether the float32 sum is inexact (NumPy rounds twice).
"""
from collections import namedtuple

import numpy as np

from fp16_bits import (CANON_NAN, INF, NAN, NORMAL, SUBNORMAL, ZERO,  # noqa: F401
                       CLASS_NAMES, class_counts, classify, fields, is_nan,
                       nan_rule, u16, value)

UNIT_EXP = -24                       # the model counts in units of 2^-24
OVERFLOW_UNITS = 65520 << 24         # [FADD-7]: |v| >= 65520 rounds to Inf
POS_INF, NEG_INF = 0x7C00, 0xFC00

Model = namedtuple("Model", "s tie up")


def numpy_sum(a, b):
    """NumPy's float16 sum, raw bits: formed in float32, rounded to binary16."""
    with np.errstate(all="ignore"):
        return (u16(a).view(np.float16) + u16(b).view(np.float16)).view(np.uint16)


def units(x):
    """The value of each finite pattern as a signed integer count of 2^-24:
    M * 2^(F-1) with M = (e != 0) * 1024 + m and F = max(e, 1). Below 2^41,
    so int64 is exact. Meaningless for Inf and NaN (the caller masks them)."""
    s, e, m = fields(x)
    mag = (m + np.where(e != 0, 1024, 0)) << (np.maximum(e, 1) - 1)
    return np.where(s == 1, -mag, mag)


def bitlen(n):
    """The bit length of each non-negative int64 below 2^53 (0 for 0)."""
    _, exp = np.frexp(n.astype(np.float64))
    return exp.astype(np.int64)


def round_units(mag):
    """[FADD-7] on a magnitude in units of 2^-24 (> 0): the binary16 pattern
    (sign clear) nearest to it, ties to even m, >= 65520 to Inf.
    Returns (bits, tie, up): tie when mag is exactly half way between two
    neighbours of the grid (65520 included), up when it rounds away from
    zero by a tie or above one."""
    L = bitlen(mag)
    sh = np.maximum(L - 11, 0)                 # the spacing q is 2^sh units
    n = mag >> sh
    low = mag & ((np.int64(1) << sh) - 1)
    half = np.where(sh > 0, np.int64(1) << np.maximum(sh - 1, 0), 0)
    tie = (sh > 0) & (low == half)
    up = (sh > 0) & ((low > half) | (tie & ((n & 1) == 1)))
    R = (n + up) << sh                         # the rounded magnitude, in units
    F = np.maximum(bitlen(R) - 10, 1)          # R = M * 2^(F-1), M < 2048
    bits = (F - 1) * 1024 + (R >> (F - 1))
    bits = np.where(mag >= OVERFLOW_UNITS, POS_INF, bits)
    return bits, tie, up


def model(a, b):
    """The reference model. Returns Model(s, tie, up), uint16 and two masks
    (tie and up are False wherever an operand isn't finite)."""
    a, b = u16(a), u16(b)
    sa, _, _ = fields(a)
    sb, _, _ = fields(b)
    ca, cb = classify(a), classify(b)
    finite = (ca <= NORMAL) & (cb <= NORMAL)
    v = np.where(finite, units(a) + units(b), 0)
    mag = np.abs(v)
    bits, tie, up = round_units(np.maximum(mag, 1))
    s = np.where(v < 0, bits | 0x8000, bits)
    s = np.where(v == 0, (sa & sb) << 15, s)             # [FADD-6]: -0 only for -0 + -0
    inf_a, inf_b = ca == INF, cb == INF
    s = np.where(inf_b, b.astype(np.int64), s)            # [FADD-5]: finite + Inf
    s = np.where(inf_a, a.astype(np.int64), s)
    invalid = (ca == NAN) | (cb == NAN) | (inf_a & inf_b & (sa != sb))
    s = np.where(invalid, CANON_NAN, s)                   # [FADD-8]
    nz = finite & (v != 0)
    return Model(u16(s), tie & nz, up & nz)


def oracle(a, b):
    """Return (expected_numpy, expected_model, raw): NumPy's sum with every NaN
    as 0x7E00, the model's sum, and NumPy's raw bits."""
    raw = numpy_sum(a, b)
    return nan_rule(raw), model(a, b).s, raw


def compare(a, b, s):
    """The testplan's comparison: s must equal both expected values exactly,
    a NaN as 0x7E00. Returns (bad, expected_numpy, expected_model, raw)."""
    exp_np, exp_model, raw = oracle(a, b)
    s = u16(s)
    bad = (s != exp_np) | (s != exp_model)
    return bad, exp_np, exp_model, raw


def fadd5(a, b):
    """[FADD-5] and [FADD-6] coded from the table, with no arithmetic.

    Returns (want, sign): want is the exact result bits wherever the table
    fixes them (a zero, Inf or NaN operand, or x + (-x)), and -1 where both
    operands are finite non-zero and the sum isn't zero ([FADD-7] decides).
    sign is then the sign of the operand with the larger magnitude (bits 14
    to 0 compared as integers), and -1 elsewhere."""
    a, b = u16(a).astype(np.int64), u16(b).astype(np.int64)
    ca, cb = classify(a), classify(b)
    sa, sb = a >> 15, b >> 15
    fin_a = (ca == SUBNORMAL) | (ca == NORMAL)
    fin_b = (cb == SUBNORMAL) | (cb == NORMAL)
    cancel = fin_a & fin_b & ((a ^ b) == 0x8000)          # x + (-x)
    want = np.select(
        [(ca == NAN) | (cb == NAN),
         (ca == INF) & (cb == INF) & (sa != sb),
         ca == INF,
         cb == INF,
         (ca == ZERO) & (cb == ZERO),
         ca == ZERO,
         cb == ZERO,
         cancel],
        [CANON_NAN, CANON_NAN, a, b, (sa & sb) << 15, b, a, 0],
        -1)
    bigger_a = (a & 0x7FFF) >= (b & 0x7FFF)
    sign = np.where(want < 0, np.where(bigger_a, sa, sb), -1)
    return want, sign


def f32_inexact(a, b):
    """For finite pairs: the float32 sum differs from the exact sum (float64
    is exact here: at most 41 significant bits). False elsewhere."""
    finite = (classify(a) <= NORMAL) & (classify(b) <= NORMAL)
    va, vb = value(a), value(b)
    with np.errstate(all="ignore"):
        s32 = (va.astype(np.float32) + vb.astype(np.float32)).astype(np.float64)
        exact = va + vb
    return finite & (s32 != exact)


def alignment(a, b):
    """The alignment distance d = |F_a - F_b|, F = max(e, 1), for finite pairs;
    -1 elsewhere."""
    _, ea, _ = fields(a)
    _, eb, _ = fields(b)
    finite = (classify(a) <= NORMAL) & (classify(b) <= NORMAL)
    return np.where(finite, np.abs(np.maximum(ea, 1) - np.maximum(eb, 1)), -1)
