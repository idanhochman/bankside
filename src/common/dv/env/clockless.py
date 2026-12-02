"""The cocotb driver for a clockless fp16 unit, on one lane or 1024. Owner: DV.

Shared by fp16_mul and fp16_add (their testplans, "Harness"). Neither unit
has a clock: a vector is applied by setting `a` and `b`, waiting 1 ns of
simulated time so Verilator evaluates the logic, and reading the output
(`p` for the multiplier, `s` for the adder; the caller names it).

- `apply_single`: one pair per step, on the unit as the toplevel.
- `apply_wide`: 1024 lanes per step, on a wide wrapper (`lanes.py`).
- `seed`, `rng`, `rerun`: the run's seed, a NumPy generator drawn from it,
  and the one-test command that replays it.
"""
import os
import random

import cocotb
import numpy as np
from cocotb.triggers import Timer

from lanes import LANES, shuffled, steps, unpack

MAX_REPORT = 10


def seed():
    return int(os.environ.get("OPENDV_SEED", cocotb.RANDOM_SEED))


def rng():
    """A NumPy generator drawn from cocotb's seeded `random`: replays with the seed."""
    return np.random.default_rng(random.getrandbits(64))


def rerun(target, test):
    return f"src/common/util/opendv run {target}:{test} --seed {seed()}"


async def apply_single(dut, a, b, out):
    """Apply each pair in turn on the single-lane toplevel; return the
    output named `out`, one uint16 per pair."""
    r = np.empty(len(a), dtype=np.uint16)
    sig_a, sig_b, sig_r = dut.a, dut.b, getattr(dut, out)
    for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
        sig_a.value = x
        sig_b.value = y
        await Timer(1, "ns")
        r[i] = sig_r.value.to_unsigned()
    return r


async def apply_wide(dut, a, b, out):
    """Apply the pairs 1024 at a time on a wide wrapper; return (r, lane),
    in the order given. The last step's unused lanes get 0 and 0."""
    n = len(a)
    r = []
    sig_r = getattr(dut, out)
    for va, vb in steps(a, b):
        dut.a.value = va
        dut.b.value = vb
        await Timer(1, "ns")
        r.append(unpack(sig_r.value.to_unsigned()))
    r = np.concatenate(r)
    lane = np.arange(n) % LANES
    return r[:n], lane


async def apply_wide_shuffled(dut, a, b, out):
    """A whole set on a wide wrapper: shuffle the pairs over the steps and
    lanes with the run's seed, apply them, and return (r, lane) in the set's
    own order."""
    sa, sb, order = shuffled(rng(), a, b)
    rs, lanes = await apply_wide(dut, sa, sb, out)
    r = np.empty_like(rs)
    lane = np.empty_like(lanes)
    r[order], lane[order] = rs, lanes
    return r, lane
