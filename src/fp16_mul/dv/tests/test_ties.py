"""test_ties: every exact tie of the testplan's families (6919 vectors,
shuffled by the seed): C5's 3367 ties in [1, 2) x [1, 2), the 1024
subnormal-range ties x * 0.5 with both signs of x, and every pair with
exact product 65520 or 2^-25 with four sign combinations.

Checked against the oracle, and separately: every result's m is even (0 and
Inf count as even). [FMUL-7], [FMUL-6].
"""
import cocotb
import numpy as np

import stimulus as st
from harness import apply_single, check, rng, shuffled, start

TARGET, TEST = "fp16_mul", "test_ties"


@cocotb.test()
async def test_ties(dut):
    start(dut, TARGET, TEST)
    _, _, odd = st.c5_ties()
    assert (int(odd.sum()), int((~odd).sum())) == (1692, 1675), \
        "C5's ties are not the spec's 1692 odd-below and 1675 even-below"
    _, _, n65520, n2m25 = st.bound_ties()
    assert (n65520, n2m25) == (352, 24), "the bound ties are not 352 and 24"
    a, b, _ = shuffled(rng(), *st.ties())
    assert len(a) == 6919
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what="ties")
    odd_m = (p & 1) == 1
    assert not odd_m.any(), (
        f"[FMUL-7] {int(odd_m.sum())} ties rounded to an odd m, e.g. " +
        ", ".join(f"0x{int(x):04X} x 0x{int(y):04X} = 0x{int(z):04X}"
                  for x, y, z in zip(a[odd_m][:5], b[odd_m][:5], p[odd_m][:5])))
