"""test_sweep: weighted random pairs (testplan, "Sweeps"), 2^18 per seed by
default (+N=<pairs> changes it). The draws are stimulus.sweep_pairs.

Before the first vector the test checks its own stimulus, from the reference
model's results: at least 1% of the results in each of the five classes, in
each sign of subnormal, normal and Inf, and in +0; at least 0.02% -0; at
least 0.5% exact ties; at least 5% inexact float32 sums. Then every result
is checked against both oracles and counted in the coverage bins.
[FADD-7], [FADD-6], [FADD-8], VER-4.
"""
import cocotb

import stimulus as st
from fadd import f32_inexact, model
from fadd_coverage import sample_results
from harness import apply_single, check, rng, start

TARGET, TEST = "fp16_add", "test_sweep"


@cocotb.test()
async def test_sweep(dut):
    start(dut, TARGET, TEST)
    n = int(cocotb.plusargs.get("N", 1 << 18))
    a, b = st.sweep_pairs(rng(), n)
    r = model(a, b)
    shares = st.sweep_shares(a, b, r.s, r.tie, f32_inexact(a, b))
    dut._log.info("stimulus shares: %s",
                  ", ".join(f"{name} {s:.2%}" for name, s, _ in shares))
    low = [f"{name} {s:.3%} < {m:.2%}" for name, s, m in shares if s < m]
    assert not low, "the sweep's stimulus misses its floors: " + ", ".join(low)
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what=f"{n} weighted random pairs")
    sample_results(a, b, s)
