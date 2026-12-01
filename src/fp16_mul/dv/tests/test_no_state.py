"""test_no_state: [FMUL-3], [FMUL-11]. Each of the 43 worked-case pairs is
applied right after each of 16 predecessors (stimulus.PREDECESSORS, the last
being the pair itself): 688 two-vector sequences, 1376 vectors, in an order
shuffled by the seed.

Every vector is checked against the oracle, and each worked pair must give
the same p after every predecessor. The first vector of the run, at
power-up, is checked like any other.
"""
import cocotb
import numpy as np

import stimulus as st
from fp16 import u16
from harness import apply_single, check, rng, start
from spec_tables import worked_cases

TARGET, TEST = "fp16_mul", "test_no_state"


@cocotb.test()
async def test_no_state(dut):
    start(dut, TARGET, TEST)
    seqs = []
    for r in worked_cases():
        for pred in st.PREDECESSORS:
            seqs.append((pred or (r.a, r.b), (r.a, r.b), r.num))
    order = rng().permutation(len(seqs))
    seqs = [seqs[i] for i in order]
    a = u16([v[0] for s in seqs for v in s[:2]])
    b = u16([v[1] for s in seqs for v in s[:2]])
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what=f"{len(seqs)} sequences")
    second = p[1::2]
    nums = np.array([s[2] for s in seqs])
    for n in np.unique(nums):
        got = set(second[nums == n].tolist())
        assert len(got) == 1, f"[FMUL-3] worked case #{n} gives {sorted(got)} " \
                              "depending on the vector before it"
