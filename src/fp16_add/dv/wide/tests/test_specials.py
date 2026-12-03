"""test_specials: C1, each of the spec's 13 special operands against all
65536 patterns, in both orders (1703936 pairs, 1024 lanes per step, pairs
and lanes shuffled by the seed).

Checked against both oracles; and against the [FADD-5] table coded directly
on every pair (fadd.fadd5: a zero operand gives the other bit for bit, or
[FADD-6]'s zero; an Inf operand gives that Inf, or 0x7E00 for the other Inf
or a NaN); the result classes equal fadd_check.out's C1; and
s(x, y) = s(y, x) on every pair. [FADD-4], [FADD-5], [FADD-8], [FADD-10].
"""
import cocotb
import numpy as np

import stimulus as st
from fadd import fadd5
from harness import check_class_counts, check_rule, run_wide_set, start

TARGET, TEST = "fp16_add_wide", "test_specials"


@cocotb.test()
async def test_specials(dut):
    start(dut, TARGET, TEST)
    a, b = st.c1_specials()
    assert len(a) == 1703936
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "C1")
    want, _ = fadd5(a, b)
    assert np.all(want >= 0), "every C1 pair has a special operand"
    check_rule(dut, TARGET, TEST, a, b, s, s != want, "the [FADD-5] table", lane=lane)
    check_class_counts("C1", s)
    half = len(s) // 2                     # c1_specials: (x, y) first, then (y, x)
    assert np.array_equal(a[:half], b[half:]) and np.array_equal(b[:half], a[half:])
    check_rule(dut, TARGET, TEST, a[:half], b[:half], s[:half], s[:half] != s[half:],
               "[FADD-10] s(a, b) = s(b, a)")
