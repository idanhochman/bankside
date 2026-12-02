"""test_nan_classes: every NaN pattern (2046: quiet and signalling, both
signs, every payload) against 16 non-NaN operands in both orders, every NaN
against every NaN, and the two Inf - Inf pairs (4251590 pairs, 1024 lanes
per step, shuffled by the seed).

Every result must be exactly 0x7E00 (both oracles with the NaN rule, and
s = 0x7E00 checked directly); each pair's swap is in the set and gives the
same s. [FADD-4], [FADD-8], [FADD-10], VER-4.
"""
import cocotb

import stimulus as st
from fadd import CANON_NAN
from harness import check_rule, check_swapped, run_wide_set, start

TARGET, TEST = "fp16_add_wide", "test_nan_classes"


@cocotb.test()
async def test_nan_classes(dut):
    start(dut, TARGET, TEST)
    a, b = st.nan_classes()
    assert len(a) == 4251590
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "every NaN class, Inf - Inf")
    check_rule(dut, TARGET, TEST, a, b, s, s != CANON_NAN, "[FADD-8] s = 0x7E00",
               lane=lane)
    check_swapped(dut, TARGET, TEST, a, b, s)
