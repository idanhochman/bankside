"""test_swapped: [FMUL-10]. The sweep's draws, 2^17 pairs per seed by default
(+N=<pairs> changes it), each applied as (a, b) and then (b, a).

The two p are compared with each other, bit for bit and with no oracle (a
NaN must match too); both are also checked against the oracle.
"""
import cocotb
import numpy as np

import stimulus as st
from harness import apply_single, check, rng, start

TARGET, TEST = "fp16_mul", "test_swapped"


@cocotb.test()
async def test_swapped(dut):
    start(dut, TARGET, TEST)
    n = int(cocotb.plusargs.get("N", 1 << 17))
    a, b = st.sweep_pairs(rng(), n)
    va = np.empty(2 * n, dtype=np.uint16)
    vb = np.empty(2 * n, dtype=np.uint16)
    va[0::2], vb[0::2] = a, b
    va[1::2], vb[1::2] = b, a
    p = await apply_single(dut, va, vb)
    pab, pba = p[0::2], p[1::2]
    diff = pab != pba
    assert not diff.any(), (
        f"[FMUL-10] {int(diff.sum())} pairs give different p when swapped, e.g. " +
        ", ".join(f"p(0x{int(x):04X}, 0x{int(y):04X}) = 0x{int(u):04X} but "
                  f"p(b, a) = 0x{int(v):04X}"
                  for x, y, u, v in zip(a[diff][:5], b[diff][:5], pab[diff][:5],
                                        pba[diff][:5])))
    check(dut, TARGET, TEST, va, vb, p, what=f"{n} pairs, both orders")
