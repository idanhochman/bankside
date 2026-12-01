"""test_subnormals: C3, every subnormal, both signs, against m in {0, 0x155, 0x3FF} at every
exponent field 0..30
(190278 pairs, 1024 lanes per step, shuffled by the seed).

Checked against the oracle; the result classes equal fmul_check.out's C3.
[FMUL-4], [FMUL-7].
"""
import cocotb

import stimulus as st
from harness import check_class_counts, run_wide_set, start

TARGET, TEST = "fp16_mul_wide", "test_subnormals"


@cocotb.test()
async def test_subnormals(dut):
    start(dut, TARGET, TEST)
    a, b = st.c3_subnormals()
    assert len(a) == 190278
    p = await run_wide_set(dut, TARGET, TEST, a, b, "C3")
    check_class_counts("C3", p)
