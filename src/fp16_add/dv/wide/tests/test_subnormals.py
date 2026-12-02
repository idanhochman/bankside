"""test_subnormals: C3, every subnormal, both signs, with m in {0, 0x155,
0x3FF} at every exponent field 0..30 (190278); and every ordered pair of
non-zero subnormals, both signs (2046^2 = 4186116). 4376394 pairs, 1024
lanes per step, shuffled by the seed.

Checked against both oracles; C3's result classes equal fadd_check.out's.
On the subnormal pairs, a check that uses neither oracle: every such sum is
exact ([FADD-7]), so bits 14 to 0 of s equal |ma +- mb| and bit 15 its sign,
or s = +0 when it is zero (3136518 subnormal, 1047552 normal, 2046 +0); and
each pair's swap gives the same s. [FADD-4], [FADD-7], [FADD-6], [FADD-10].
"""
import cocotb

import stimulus as st
from harness import (check_class_counts, check_rule, check_swapped, run_wide_set,
                     start)

TARGET, TEST = "fp16_add_wide", "test_subnormals"
N_C3 = 190278


@cocotb.test()
async def test_subnormals(dut):
    start(dut, TARGET, TEST)
    a, b = st.subnormals()
    assert len(a) == 4376394
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "C3 and every subnormal pair")
    check_class_counts("C3", s[:N_C3])
    pa, pb, ps, pl = a[N_C3:], b[N_C3:], s[N_C3:], lane[N_C3:]
    check_rule(dut, TARGET, TEST, pa, pb, ps, ps != st.subnormal_exact(pa, pb),
               "[FADD-7] a subnormal pair's sum is exact", lane=pl)
    check_class_counts("subnormal pairs", ps,
                       want={"zero": 2046, "subnormal": 3136518, "normal": 1047552})
    check_swapped(dut, TARGET, TEST, pa, pb, ps)
