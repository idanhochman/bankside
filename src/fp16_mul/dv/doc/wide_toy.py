"""The wide harness's toy example (review page wide_harness.md). Owner: DV.

Four pairs go through the same code the wide tests use
(src/common/dv/env/lanes.py, dv/env/fp16.py): shuffled by a seed into lanes, packed into the wrapper's
16384-bit `a` and `b`, checked lane by lane against the oracle. The `p` here
is not from the RTL: it is the expected value with lanes 1 and 2 swapped,
what a wrapper with two lanes crossed would give, to show the check
catching it. Run from the repo root:

    .venv/bin/python src/fp16_mul/dv/doc/wide_toy.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "common", "dv", "env"))  # lanes.py
sys.path.insert(0, os.path.join(HERE, "..", "env"))

import numpy as np  # noqa: E402

import lanes  # noqa: E402
from fp16 import compare, u16  # noqa: E402

a = u16([0x3C01, 0x5FE0, 0x0001, 0x7C01])      # worked cases #5, #11, #21, #39
b = u16([0x3E00, 0x5810, 0x3800, 0x3C00])
print("pairs:      " + "  ".join(f"0x{x:04X}*0x{y:04X}" for x, y in zip(a, b)))

r = np.random.default_rng(7)                    # in a test: drawn from the run's seed
sa, sb, order = lanes.shuffled(r, a, b)
print("order:      " + "  ".join(f"pair {i} -> lane {lane}" for lane, i in enumerate(order)))

(pa, pb), = lanes.steps(sa, sb)                 # one step: 4 pairs, 1020 lanes of 0 x 0
mask = (1 << 64) - 1
print(f"packed a:   ...0x{pa & mask:016X}  (low 64 bits, lane 0 rightmost)")
print(f"packed b:   ...0x{pb & mask:016X}")

_, expected, raw = compare(sa, sb, np.zeros(4, dtype=np.uint16))
print("expected:   " + "  ".join(f"lane {i} 0x{e:04X}" for i, e in enumerate(expected)) +
      "   (NumPy raw: " + " ".join(f"0x{w:04X}" for w in raw) + ")")

p = expected.copy()
p[[1, 2]] = p[[2, 1]]                           # a wrapper with lanes 1 and 2 crossed
packed_p = lanes.pack(np.concatenate([p, np.zeros(lanes.LANES - 4, dtype=np.uint16)]))
print(f"packed p:   ...0x{packed_p & mask:016X}")
got = lanes.unpack(packed_p)[:4]
bad, _, _ = compare(sa, sb, got)
for lane in range(4):
    print(f"lane {lane}: a=0x{sa[lane]:04X} b=0x{sb[lane]:04X} p=0x{got[lane]:04X} "
          f"expected=0x{expected[lane]:04X}  {'MISMATCH' if bad[lane] else 'ok'}")
