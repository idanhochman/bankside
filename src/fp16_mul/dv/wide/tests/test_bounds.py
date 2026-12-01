"""test_bounds: C4, every positive finite non-zero a, with the 4 patterns of b nearest each of
65520/a, 2^-14/a and 2^-25/a, where finite and non-zero
(301048 pairs, 1024 lanes per step, shuffled by the seed).

Checked against the oracle; the result classes equal fmul_check.out's C4.
[FMUL-7].
"""
import cocotb

import stimulus as st
from harness import check_class_counts, run_wide_set, start

TARGET, TEST = "fp16_mul_wide", "test_bounds"


@cocotb.test()
async def test_bounds(dut):
    start(dut, TARGET, TEST)
    a, b = st.c4_bounds()
    assert len(a) == 301048
    p = await run_wide_set(dut, TARGET, TEST, a, b, "C4")
    check_class_counts("C4", p)
