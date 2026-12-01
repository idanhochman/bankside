"""test_specials: C1, each of the spec's 13 special operands against all
65536 patterns, in both orders (1703936 pairs, 1024 lanes per step, pairs
and lanes shuffled by the seed).

Checked against the oracle; the result classes equal fmul_check.out's C1;
and p(s, y) = p(y, s) on every pair. [FMUL-5], [FMUL-8], [FMUL-10].
"""
import cocotb
import numpy as np

import stimulus as st
from harness import check_class_counts, run_wide_set, start

TARGET, TEST = "fp16_mul_wide", "test_specials"


@cocotb.test()
async def test_specials(dut):
    start(dut, TARGET, TEST)
    a, b = st.c1_specials()
    p = await run_wide_set(dut, TARGET, TEST, a, b, "C1")
    check_class_counts("C1", p)
    half = len(p) // 2                     # c1_specials: (s, y) first, then (y, s)
    assert np.array_equal(a[:half], b[half:]) and np.array_equal(b[:half], a[half:])
    diff = p[:half] != p[half:]
    assert not diff.any(), f"[FMUL-10] {int(diff.sum())} C1 pairs differ when swapped"
