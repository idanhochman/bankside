"""test_worked_cases: the spec's 43 worked cases, each in the given order and
swapped (86 vectors, in an order shuffled by the seed).

Each `p` must equal the spec's own `p` column and the oracle (a second
expected value, so an oracle fault can't pass), and #42 and #43 give the
same `p`. [FMUL-5] to [FMUL-8], [FMUL-10].
"""
import cocotb
import numpy as np

from fp16 import u16
from harness import apply_single, check, rng, shuffled, start
from spec_tables import worked_cases

TARGET, TEST = "fp16_mul", "test_worked_cases"


@cocotb.test()
async def test_worked_cases(dut):
    start(dut, TARGET, TEST)
    rows = worked_cases()
    num = np.array([r.num for r in rows] * 2)
    a = u16([r.a for r in rows] + [r.b for r in rows])
    b = u16([r.b for r in rows] + [r.a for r in rows])
    spec_p = u16([r.p for r in rows] * 2)
    a, b, spec_p, num, _ = shuffled(rng(), a, b, spec_p, num)
    dut._log.info("order: %s", " ".join(f"#{n}" for n in num))
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what="43 worked cases, both orders",
          expected=spec_p)
    p42, p43 = set(p[num == 42].tolist()), set(p[num == 43].tolist())
    assert p42 == p43 and len(p42) == 1, \
        f"[FMUL-10] #42 gives {p42}, #43 gives {p43}: not one and the same p"
