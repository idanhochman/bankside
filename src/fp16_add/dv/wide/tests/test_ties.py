"""test_ties: every exact tie of the testplan's four families (2363389 pairs,
1024 lanes per step, shuffled by the seed):

- C5: a in [1, 2) and b in [2^-11, 1), both positive: 786432 ties, 393216
  rounding up and 393216 down (fadd_check.out's counts, asserted);
- C5 with both operands negated (786432);
- C5's family with b negative: 786431 ties, 392959 rounding away from zero
  and 393472 toward it (DV's own count, asserted);
- the lowest binade with ties: every a with exponent field 2, both signs,
  plus 0x0001 or 0x8001 (4094 ties of 4096 pairs).

The reference model reports every pair as an exact tie (so the set really is
ties). Checked against both oracles, and separately from both: every
result's m is even (0 and Inf count as even). [FADD-7], [FADD-6].
"""
import cocotb
import numpy as np

import stimulus as st
from fadd import model
from harness import check_rule, log_lanes, run_wide_set, start
from spec_tables import check_counts

TARGET, TEST = "fp16_add_wide", "test_ties"


def counts(up):
    return {"ties": len(up), "up": int(up.sum()), "down": int((~up).sum())}


@cocotb.test()
async def test_ties(dut):
    start(dut, TARGET, TEST)
    a, b, up, fam = st.ties()
    want = [check_counts()["C5"], check_counts()["C5"],
            {"ties": 786431, "up": 392959, "down": 393472}, {"ties": 4094}]
    for i, w in enumerate(want):
        got = counts(up[fam == i])
        assert {k: got[k] for k in w} == w, f"tie family {i}: {got}, want {w}"
    assert len(a) == 2363389
    assert np.all(model(a, b).tie), "the reference model calls some pair not a tie"
    s, lane = await run_wide_set(dut, TARGET, TEST, a, b, "ties")
    log_lanes(dut, "the first tie of each family", a, b, s, lane,
              [int(np.flatnonzero(fam == i)[0]) for i in range(4)])
    check_rule(dut, TARGET, TEST, a, b, s, (s & 1) == 1,
               "[FADD-7] a tie rounds to an even m", lane=lane)
