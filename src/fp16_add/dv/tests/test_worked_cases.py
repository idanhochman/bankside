"""test_worked_cases: the spec's 49 worked cases, each in the given order and
swapped (98 vectors, in an order shuffled by the seed).

Each `s` must equal the spec's own `s` column and both oracles (a third
expected value, so a fault shared by the oracles can't pass); each row's two
orders give the same `s`, and #48 and #49 give the same `s`.
[FADD-5] to [FADD-8], [FADD-10].
"""
import cocotb
import numpy as np

from fadd import u16
from harness import apply_single, check, fail, rng, shuffled, start
from spec_tables import worked_cases

TARGET, TEST = "fp16_add", "test_worked_cases"


@cocotb.test()
async def test_worked_cases(dut):
    start(dut, TARGET, TEST)
    rows = worked_cases()
    num = np.array([r.num for r in rows] * 2)
    a = u16([r.a for r in rows] + [r.b for r in rows])
    b = u16([r.b for r in rows] + [r.a for r in rows])
    spec_s = u16([r.s for r in rows] * 2)
    a, b, spec_s, num, _ = shuffled(rng(), a, b, spec_s, num)
    dut._log.info("order: %s", " ".join(f"#{n}" for n in num))
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what="49 worked cases, both orders",
          expected=spec_s)
    for n in np.unique(num):
        got = set(s[num == n].tolist())
        if len(got) != 1:
            fail(dut, TARGET, TEST, f"[FADD-10] worked case #{n} gives "
                 f"{[hex(x) for x in sorted(got)]} in its two orders")
    s48, s49 = set(s[num == 48].tolist()), set(s[num == 49].tolist())
    if s48 != s49:
        fail(dut, TARGET, TEST, f"[FADD-10] #48 gives {s48}, #49 gives {s49}")
