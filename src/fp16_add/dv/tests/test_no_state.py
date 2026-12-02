"""test_no_state: [FADD-3], [FADD-11]. Each of the 49 worked-case pairs is
applied right after each of 16 predecessors (stimulus.PREDECESSORS, the last
being the pair itself): 784 two-vector sequences, 1568 vectors, in an order
shuffled by the seed.

Every vector is checked against both oracles, and each worked pair must give
the same s after every predecessor. The first vector of the run, at
power-up, is checked like any other.
"""
import cocotb
import numpy as np

import stimulus as st
from fadd import u16
from harness import apply_single, check, fail, rng, start
from spec_tables import worked_cases

TARGET, TEST = "fp16_add", "test_no_state"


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
    assert len(seqs) == 784
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what=f"{len(seqs)} sequences")
    second = s[1::2]
    nums = np.array([q[2] for q in seqs])
    for n in np.unique(nums):
        got = set(second[nums == n].tolist())
        if len(got) != 1:
            fail(dut, TARGET, TEST, f"[FADD-3] worked case #{n} gives "
                 f"{[hex(x) for x in sorted(got)]} depending on the vector before it")
