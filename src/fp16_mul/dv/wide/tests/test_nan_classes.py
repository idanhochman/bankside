"""test_nan_classes: every NaN pattern (2046) against 16 non-NaN operands in
both orders, and every NaN against every NaN (4251588 pairs, 1024 lanes per
step, shuffled by the seed).

Every result must be exactly 0x7E00 (the oracle with the NaN rule, and the
expected value checked to be 0x7E00 throughout). [FMUL-4], [FMUL-8], VER-4.
"""
import cocotb
import numpy as np

import stimulus as st
from fp16 import CANON_NAN
from harness import run_wide_set, start

TARGET, TEST = "fp16_mul_wide", "test_nan_classes"


@cocotb.test()
async def test_nan_classes(dut):
    start(dut, TARGET, TEST)
    a, b = st.nan_classes()
    assert len(a) == 4251588
    p = await run_wide_set(dut, TARGET, TEST, a, b, "every NaN class")
    assert np.all(p == CANON_NAN)
