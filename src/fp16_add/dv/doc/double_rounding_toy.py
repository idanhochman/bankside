"""The double-rounding page's toy example (review page double_rounding.md).
Owner: DV.

D1 to D6 through four references: the reference model (one rounding),
NumPy (float32, then binary16), the float32 sum itself, and a deliberately
wrong reference that rounds the exact sum to 12 significant bits first, then
to binary16. The 12-bit reference reproduces the spec's "through 12 bits"
column and fails D1, as the spec predicts. No RTL. Run from the repo root:

    .venv/bin/python src/fp16_add/dv/doc/double_rounding_toy.py
"""
from fractions import Fraction

import numpy as np

import toy_path  # noqa: F401
from fadd import bitlen, model, numpy_sum, round_units, u16, units
from spec_tables import double_rounding_rows


def through_bits(a, b, p):
    """Round the exact sum to p significant bits (RNE), then to binary16."""
    v = units(a) + units(b)
    mag = np.abs(v)
    sh = np.maximum(bitlen(mag) - p, 0)
    n, low = mag >> sh, mag & ((np.int64(1) << sh) - 1)
    half = np.where(sh > 0, np.int64(1) << np.maximum(sh - 1, 0), 0)
    up = (sh > 0) & ((low > half) | ((low == half) & ((n & 1) == 1)))
    bits, _, _ = round_units((n + up) << sh)
    return u16(np.where(v < 0, bits | 0x8000, bits))


rows = double_rounding_rows()
a, b = u16([r.a for r in rows]), u16([r.b for r in rows])
m, w, t12 = model(a, b).s, numpy_sum(a, b), through_bits(a, b, 12)
f32 = a.view(np.float16).astype(np.float32) + b.view(np.float16).astype(np.float32)
print("row  a       b       exact sum (2^-24 units)  float32 exact?  spec s  model   NumPy   12 bits  12 bits = spec?")
fails = 0
for r, x, y, ms, ws, ts, f, ua, ub in zip(rows, a, b, m, w, t12, f32, units(a), units(b)):
    exact = Fraction(int(ua) + int(ub), 1 << 24)
    ok12 = int(ts) == r.s
    fails += not ok12
    print(f"{r.name}   0x{int(x):04X}  0x{int(y):04X}  {int(ua) + int(ub):>23}  "
          f"{str(Fraction(float(f)) == exact):>14}  0x{r.s:04X}  0x{int(ms):04X}  0x{int(ws):04X}  "
          f"0x{int(ts):04X}   {'yes' if ok12 else 'NO: FAIL'}"
          f"{'' if int(ts) == r.through12 else '  (!= the spec column)'}")
print(f"the 12-bit reference fails {fails} row(s); it equals the spec's 'through 12 bits' "
      f"column on {sum(int(t) == r.through12 for t, r in zip(t12, rows))} of {len(rows)}")
