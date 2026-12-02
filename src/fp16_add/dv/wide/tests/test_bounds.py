"""test_bounds: C4, every positive finite a, with the 4 patterns of b nearest
65520 - a (the overflow bound) and the 5 negative patterns nearest -a
(cancellation, x + (-x) included) (206328); and the same pairs with both
operands negated (206328). 412656 pairs, 1024 lanes per step, shuffled by
the seed.

Checked against both oracles; the positive half's result classes equal
fadd_check.out's C4; and, apart from both oracles, the negated half gives
the positive half's results with the sign flipped, except that its zeros are
still +0 ([FADD-6]). [FADD-7], [FADD-6].
"""
import cocotb
import numpy as np

import stimulus as st
from harness import check_class_counts, check_rule, run_wide_set, start

TARGET, TEST = "fp16_add_wide", "test_bounds"


@cocotb.test()
async def test_bounds(dut):
    start(dut, TARGET, TEST)
    a, b = st.bounds()
    assert len(a) == 412656
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "C4 and C4 negated")
    h = len(a) // 2
    check_class_counts("C4", s[:h])
    mirror = np.where(s[:h] == 0, 0, s[:h] ^ 0x8000)
    check_rule(dut, TARGET, TEST, a[h:], b[h:], s[h:], s[h:] != mirror,
               "[FADD-6] -a + -b = -(a + b), and x + (-x) = +0", lane=lane[h:])
