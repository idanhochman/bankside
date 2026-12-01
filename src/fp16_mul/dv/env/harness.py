"""cocotb harness for fp16_mul, on both targets. Owner: DV.

fp16_mul has no clock ([FMUL-1]): a vector is applied by setting `a` and `b`,
waiting 1 ns of simulated time so Verilator evaluates the logic, and reading
`p` (testplan, "Harness").

- `fp16_mul` target: one pair per step, `apply_single`.
- `fp16_mul_wide` target: 1024 lanes per step, `apply_wide`. Lane l takes
  bits [16l+15 : 16l] of the wrapper's `a`, `b` and `p`. The pairs are
  shuffled with the run's seed, so which lane a pair lands in changes with
  the seed.

`check` is the testplan's comparison ("The NaN comparison"), and fails the
test with the first mismatches, the seed and the rerun command.
"""
import os
import random

import cocotb
import numpy as np
from cocotb.triggers import Timer

from fp16 import compare, u16
from selfcheck import worked_case_check

LANES = 1024
MAX_REPORT = 10


def seed():
    return int(os.environ.get("OPENDV_SEED", cocotb.RANDOM_SEED))


def rng():
    """A NumPy generator drawn from cocotb's seeded `random`: replays with the seed."""
    return np.random.default_rng(random.getrandbits(64))


def rerun(target, test):
    return f"src/common/util/opendv run {target}:{test} --seed {seed()}"


def start(dut, target, test):
    """Before the first vector: the oracle's worked-case check, so a broken
    oracle fails loudly instead of agreeing with broken RTL."""
    bad = worked_case_check()
    assert not bad, "the oracle fails its worked-case check:\n  " + "\n  ".join(bad)
    dut._log.info("oracle worked-case check: ok; seed %d; rerun: %s",
                  seed(), rerun(target, test))


def shuffled(r, *arrays):
    """The arrays in one seeded random order, and the order used."""
    order = r.permutation(len(arrays[0]))
    return [np.asarray(x)[order] for x in arrays] + [order]


async def apply_single(dut, a, b):
    """Apply each pair in turn on the single-lane toplevel; return p."""
    p = np.empty(len(a), dtype=np.uint16)
    sig_a, sig_b, sig_p = dut.a, dut.b, dut.p
    for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
        sig_a.value = x
        sig_b.value = y
        await Timer(1, "ns")
        p[i] = sig_p.value.to_unsigned()
    return p


def pack(x):
    """1024 uint16 lanes as one integer, lane l at bits [16l+15 : 16l]."""
    return int.from_bytes(u16(x).astype("<u2").tobytes(), "little")


def unpack(v):
    return np.frombuffer(v.to_bytes(2 * LANES, "little"), dtype="<u2").astype(np.uint16)


async def apply_wide(dut, a, b):
    """Apply the pairs 1024 at a time on the wide wrapper; return (p, lane),
    in the order given. The last step's unused lanes get 0 x 0."""
    n = len(a)
    steps = -(-n // LANES)
    pad = steps * LANES - n
    pa = np.concatenate([u16(a), np.zeros(pad, dtype=np.uint16)])
    pb = np.concatenate([u16(b), np.zeros(pad, dtype=np.uint16)])
    p = np.empty(steps * LANES, dtype=np.uint16)
    for s in range(steps):
        lo = s * LANES
        dut.a.value = pack(pa[lo:lo + LANES])
        dut.b.value = pack(pb[lo:lo + LANES])
        await Timer(1, "ns")
        p[lo:lo + LANES] = unpack(dut.p.value.to_unsigned())
    lane = np.arange(n) % LANES
    return p[:n], lane


def check(dut, target, test, a, b, p, lane=None, what="", expected=None):
    """The NaN comparison: p equals the oracle exactly, a NaN as 0x7E00.
    Also, when given, `expected` (a second expected value, e.g. the spec's
    own p column) must equal p. Fails the test with the first mismatches."""
    bad, exp, raw = compare(a, b, p)
    if expected is not None:
        bad = bad | (u16(expected) != u16(p))
    n_bad = int(bad.sum())
    dut._log.info("%s%d pairs checked, %d mismatches", what and what + ": ", len(a), n_bad)
    if n_bad:
        lines = []
        for i in np.flatnonzero(bad)[:MAX_REPORT]:
            line = (f"a=0x{int(a[i]):04X} b=0x{int(b[i]):04X} p=0x{int(p[i]):04X} "
                    f"expected=0x{int(exp[i]):04X} (NumPy raw 0x{int(raw[i]):04X})")
            if expected is not None:
                line += f" spec p=0x{int(expected[i]):04X}"
            if lane is not None:
                line += f" lane={int(lane[i])}"
            lines.append(line)
        msg = (f"{what or test}: {n_bad} of {len(a)} pairs mismatch; seed {seed()}; "
               f"rerun: {rerun(target, test)}\n  " + "\n  ".join(lines))
        dut._log.error(msg)
        raise AssertionError(msg)


async def run_wide_set(dut, target, test, a, b, what):
    """A whole set on the wide wrapper: shuffle the pairs over the steps and
    lanes with the run's seed, apply, check every pair, and return p in the
    set's own order."""
    sa, sb, order = shuffled(rng(), a, b)
    ps, lanes = await apply_wide(dut, sa, sb)
    p = np.empty_like(ps)
    lane = np.empty_like(lanes)
    p[order], lane[order] = ps, lanes
    check(dut, target, test, a, b, p, lane=lane, what=what)
    return p


def check_class_counts(set_name, p):
    """The result classes of a spec set equal fmul_check.out's."""
    from fp16 import class_counts
    from spec_tables import check_counts
    got, want = class_counts(p), check_counts()[set_name]["classes"]
    assert got == want, f"{set_name} result classes {got}, fmul_check.out {want}"
