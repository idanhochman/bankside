"""test_exponent_grid: C2, every pair of exponent fields 0..30, each with C2's 12 values of m, with
equal and opposite signs
(276768 pairs, 1024 lanes per step, shuffled by the seed).

Checked against the oracle; the result classes equal fmul_check.out's C2.
[FMUL-7], [FMUL-6].
"""
import cocotb

import stimulus as st
from harness import check_class_counts, run_wide_set, start

TARGET, TEST = "fp16_mul_wide", "test_exponent_grid"


@cocotb.test()
async def test_exponent_grid(dut):
    start(dut, TARGET, TEST)
    a, b = st.c2_exponent_grid()
    assert len(a) == 276768
    p = await run_wide_set(dut, TARGET, TEST, a, b, "C2")
    check_class_counts("C2", p)
