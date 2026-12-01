"""test_class_matrix: 13 operands of every class, each with both signs; every
ordered pair (676 vectors, shuffled by the seed).

Checked against the oracle, and separately against the [FMUL-5] class table
and the [FMUL-6] sign coded directly (fp16.fmul5_class), so the class check
doesn't rest on NumPy. [FMUL-4], [FMUL-5], [FMUL-6], [FMUL-8].
"""
import cocotb
import numpy as np

import stimulus as st
from fp16 import CANON_NAN, CLASS_NAMES, NAN, classify, fmul5_class
from harness import apply_single, check, rng, shuffled, start

TARGET, TEST = "fp16_mul", "test_class_matrix"


@cocotb.test()
async def test_class_matrix(dut):
    start(dut, TARGET, TEST)
    a, b, _ = shuffled(rng(), *st.class_matrix())
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what="class matrix")

    want_cls, want_sign = fmul5_class(a, b)
    got_cls = classify(p)
    got_sign = p.astype(np.int64) >> 15
    bad = np.where(want_cls >= 0, got_cls != want_cls, got_cls == NAN)
    bad |= (want_cls != NAN) & (got_sign != want_sign)
    bad |= (want_cls == NAN) & (p != CANON_NAN)
    lines = [f"a=0x{int(x):04X} b=0x{int(y):04X} p=0x{int(z):04X}: [FMUL-5] class "
             f"{CLASS_NAMES[c] if c >= 0 else 'finite product (not NaN)'}, sign {s}"
             for x, y, z, c, s in zip(a[bad], b[bad], p[bad], want_cls[bad],
                                      want_sign[bad])][:10]
    assert not bad.any(), (f"{int(bad.sum())} pairs break the [FMUL-5]/[FMUL-6] "
                           "tables:\n  " + "\n  ".join(lines))
