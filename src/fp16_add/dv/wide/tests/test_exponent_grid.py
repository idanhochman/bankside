"""test_exponent_grid: C2, every pair of exponent fields 0..30, each with C2's
12 values of m, with equal and opposite signs: every alignment distance
0..29, in additions and subtractions (276768 pairs, 1024 lanes per step,
shuffled by the seed).

Checked against both oracles; the result classes equal fadd_check.out's C2.
[FADD-7], [FADD-6].
"""
import cocotb

import stimulus as st
from harness import check_class_counts, run_wide_set, start

TARGET, TEST = "fp16_add_wide", "test_exponent_grid"


@cocotb.test()
async def test_exponent_grid(dut):
    start(dut, TARGET, TEST)
    a, b = st.c2_exponent_grid()
    assert len(a) == 276768
    s, _ = await run_wide_set(dut, TARGET, TEST, a, b, "C2")
    check_class_counts("C2", s)
