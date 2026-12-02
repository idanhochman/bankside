"""test_swapped: [FADD-10]. The sweep's draws, 2^17 pairs per seed by default
(+N=<pairs> changes it), each applied as (a, b) and then (b, a).

The two s are compared with each other, bit for bit and with no oracle (a
NaN must match too, and a zero's sign); both are also checked against both
oracles.
"""
import cocotb
import numpy as np

import stimulus as st
from harness import apply_single, check, check_rule, rng, start

TARGET, TEST = "fp16_add", "test_swapped"


@cocotb.test()
async def test_swapped(dut):
    start(dut, TARGET, TEST)
    n = int(cocotb.plusargs.get("N", 1 << 17))
    a, b = st.sweep_pairs(rng(), n)
    va = np.empty(2 * n, dtype=np.uint16)
    vb = np.empty(2 * n, dtype=np.uint16)
    va[0::2], vb[0::2] = a, b
    va[1::2], vb[1::2] = b, a
    s = await apply_single(dut, va, vb)
    sab, sba = s[0::2], s[1::2]
    check_rule(dut, TARGET, TEST, a, b, sab, sab != sba,
               "[FADD-10] s(a, b) = s(b, a)")
    check(dut, TARGET, TEST, va, vb, s, what=f"{n} pairs, both orders")
