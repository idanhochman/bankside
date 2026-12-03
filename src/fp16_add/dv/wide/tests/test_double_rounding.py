"""test_double_rounding: the spec's D1 to D6 in both orders (12), and C7: a
with exponent 2^-1 .. 2^15 and m in {0, 1, 0x200, 0x3FF}, against every b 13
to 15 binades below, both signs of b (417792): the pairs near the bounds of
the spec's double-rounding proof. 417804 pairs, 1024 lanes per step,
shuffled by the seed.

Checked against both oracles. D1 to D6: s = the table's s column, and on D1,
where they differ, s is not the "through 12 bits" column. C7: the result
classes equal fadd_check.out's (normal 417792), and exactly the spec's
149248 pairs have an inexact float32 sum, so NumPy really rounds twice on
them. [FADD-7].
"""
import cocotb
import numpy as np

import stimulus as st
from fadd import f32_inexact, u16
from harness import check, check_class_counts, fail, log_lanes, run_wide_set, start
from spec_tables import check_counts, double_rounding_rows

TARGET, TEST = "fp16_add_wide", "test_double_rounding"


@cocotb.test()
async def test_double_rounding(dut):
    start(dut, TARGET, TEST)
    rows = double_rounding_rows()
    da = u16([r.a for r in rows] + [r.b for r in rows])
    db = u16([r.b for r in rows] + [r.a for r in rows])
    ds = u16([r.s for r in rows] * 2)
    d12 = u16([r.through12 for r in rows] * 2)
    ca, cb = st.c7_double_rounding()
    n_inexact = int(f32_inexact(ca, cb).sum())
    assert n_inexact == check_counts()["C7"]["inexact32"] == 149248, \
        f"C7 has {n_inexact} inexact float32 sums, not the spec's 149248"
    a, b = np.concatenate([da, ca]), np.concatenate([db, cb])
    assert len(a) == 417804
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "D1 to D6 and C7")
    n = len(da)
    log_lanes(dut, "D row", a, b, s, lane, range(n))
    check(dut, TARGET, TEST, da, db, s[:n], what="D1 to D6, both orders", expected=ds)
    differ = ds != d12
    assert differ.sum() == 2, "D1 is the only row where 12 bits gives another result"
    if np.any(s[:n][differ] == d12[differ]):
        fail(dut, TARGET, TEST, "[FADD-7] D1 rounds through a 12-bit intermediate")
    check_class_counts("C7", s[n:])
