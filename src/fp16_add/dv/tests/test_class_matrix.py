"""test_class_matrix: 13 operands of every class, each with both signs; every
ordered pair (676 vectors, shuffled by the seed).

Checked against both oracles, and separately against the [FADD-5] table and
the [FADD-6] sign coded directly (fadd.fadd5), so the class and sign checks
don't rest on either oracle: a zero operand gives the other bit for bit,
finite + Inf the Inf, Inf - Inf and any NaN 0x7E00, x + (-x) +0, and a
finite non-zero sum the sign of the larger magnitude, never zero or NaN.
[FADD-4], [FADD-5], [FADD-6], [FADD-8].
"""
import cocotb
import numpy as np

import stimulus as st
from fadd import NAN, ZERO, classify, fadd5
from harness import apply_single, check, check_rule, rng, shuffled, start

TARGET, TEST = "fp16_add", "test_class_matrix"


@cocotb.test()
async def test_class_matrix(dut):
    start(dut, TARGET, TEST)
    a, b, _ = shuffled(rng(), *st.class_matrix())
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what="class matrix")

    want, sign = fadd5(a, b)
    got_sign = s.astype(np.int64) >> 15
    cls = classify(s)
    bad = np.where(want >= 0, s != want,
                   (got_sign != sign) | (cls == NAN) | (cls == ZERO))
    check_rule(dut, TARGET, TEST, a, b, s, bad, "the [FADD-5] table and [FADD-6] sign")
