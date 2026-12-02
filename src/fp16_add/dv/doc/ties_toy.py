"""The ties page's toy example (review page ties.md). Owner: DV.

1. One C5 tie, worked case #5 (0x3C01 + 0x1000), traced through the
   reference model's integer steps (env/fadd.py: units, round_units).
2. The same model with ties rounded away from zero instead of to even: the
   self-check's comparison with NumPy and test_ties' even-m check both catch
   it on C5. No RTL. Run from the repo root:

    .venv/bin/python src/fp16_add/dv/doc/ties_toy.py
"""
import numpy as np

import toy_path  # noqa: F401
import fadd
import stimulus as st
from fadd import CANON_NAN, bitlen, is_nan, model, numpy_sum, u16, units

a, b = u16([0x3C01]), u16([0x1000])
ua, ub = int(units(a)[0]), int(units(b)[0])
v = ua + ub
L = int(bitlen(np.array([v]))[0])
sh = max(L - 11, 0)
n, low, half = v >> sh, v & ((1 << sh) - 1), 1 << (sh - 1)
print("1. Worked case #5, 0x3C01 + 0x1000, in units of 2^-24")
print(f"   a = (1024 + 1) << (15 - 1) = {ua}      b = (1024 + 0) << (4 - 1) = {ub}")
print(f"   v = a + b = {v}; bit length {L}, so q = 2^{sh} units = 2^{sh - 24}")
print(f"   n = v >> {sh} = {n}, remainder {low} = q/2 = {half}: a tie; n is odd, so up")
r = model(a, b)
print(f"   R = (n + 1) << {sh} = {(n + 1) << sh}; s = 0x{int(r.s[0]):04X} (m = "
      f"{int(r.s[0]) & 0x3FF}, even); model says tie={bool(r.tie[0])}, up={bool(r.up[0])}")

print("2. The model with ties rounded away from zero")
ca, cb, _ = st.c5_ties()
good = fadd.round_units


def ties_away(mag):
    bits, tie, up = good(mag)
    L = bitlen(mag)
    sh = np.maximum(L - 11, 0)
    flip = tie & ~up                                   # a tie that went down to even
    R = ((mag >> sh) + 1) << sh
    F = np.maximum(bitlen(R) - 10, 1)
    away = (F - 1) * 1024 + (R >> (F - 1))
    return np.where(flip, away, bits), tie, up | flip


fadd.round_units = ties_away
s = model(ca, cb).s
fadd.round_units = good
raw = numpy_sum(ca, cb)
diff = np.where(is_nan(raw), s != CANON_NAN, raw != s)
print(f"   the self-check, model against NumPy on C5's {len(ca)} ties: "
      f"{int(diff.sum())} differ  -> FAIL")
for x, y, m, w in list(zip(ca[diff], cb[diff], s[diff], raw[diff]))[:3]:
    print(f"     0x{int(x):04X} + 0x{int(y):04X}: model 0x{int(m):04X}, NumPy 0x{int(w):04X}")
odd = (s & 1) == 1
print(f"   test_ties' even-m check on these results: {int(odd.sum())} odd  -> FAIL")
s_ok = model(ca, cb).s
print(f"   the real model: {int(np.sum(np.where(is_nan(raw), s_ok != CANON_NAN, raw != s_ok)))}"
      f" differ, {int(np.sum(s_ok & 1))} odd  -> pass")
