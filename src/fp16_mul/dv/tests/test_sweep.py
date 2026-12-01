"""test_sweep: weighted random pairs (testplan, "Sweeps"), 2^18 per seed by
default (+N=<pairs> changes it). The draws are stimulus.sweep_pairs.

Before the first vector the test checks its own stimulus: at least 1% of the
expected results in each class and each sign of each non-NaN class, and at
least 0.5% exact ties. Then every result is checked against the oracle.
[FMUL-7], [FMUL-6], [FMUL-8], VER-4.
"""
import cocotb

import stimulus as st
from fp16 import oracle
from harness import apply_single, check, rng, start
from fmul_coverage import sample_results

TARGET, TEST = "fp16_mul", "test_sweep"


@cocotb.test()
async def test_sweep(dut):
    start(dut, TARGET, TEST)
    n = int(cocotb.plusargs.get("N", 1 << 18))
    a, b = st.sweep_pairs(rng(), n)
    expected, _ = oracle(a, b)
    shares = st.sweep_shares(a, b, expected)
    dut._log.info("stimulus shares: %s",
                  ", ".join(f"{name} {s:.2%}" for name, s, _ in shares))
    low = [f"{name} {s:.2%} < {m:.1%}" for name, s, m in shares if s < m]
    assert not low, "the sweep's stimulus misses its class floors: " + ", ".join(low)
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what=f"{n} weighted random pairs")
    sample_results(a, b, p)
