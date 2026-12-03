"""test_zero_sums: every pair whose exact sum is zero (63490 vectors, shuffled
by the seed): x + (-x) for every finite non-zero x of either sign, and the
four pairs of +-0. This is every zero result of the 2^32 pairs.

Checked against both oracles, and separately: every result is +0 (0x0000)
but exactly one, (0x8000, 0x8000), which is -0 (0x8000); and, since the set
holds each pair's swap, s(a, b) = s(b, a). [FADD-6], [FADD-5], [FADD-10].
"""
import cocotb
import numpy as np

import stimulus as st
from harness import apply_single, check, check_rule, check_swapped, rng, shuffled, start

TARGET, TEST = "fp16_add", "test_zero_sums"


@cocotb.test()
async def test_zero_sums(dut):
    start(dut, TARGET, TEST)
    a, b, _ = shuffled(rng(), *st.zero_sums())
    assert len(a) == 63490
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what="every zero sum")
    neg = (a == 0x8000) & (b == 0x8000)
    want = np.where(neg, 0x8000, 0x0000)
    check_rule(dut, TARGET, TEST, a, b, s, s != want,
               "[FADD-6] +0, except (-0) + (-0) = -0")
    assert int(np.sum(s == 0x8000)) == 1 and int(np.sum(s == 0)) == 63489
    check_swapped(dut, TARGET, TEST, a, b, s)
