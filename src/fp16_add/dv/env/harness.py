"""cocotb harness for fp16_add, on both targets. Owner: DV.

fp16_add has no clock ([FADD-1]): a vector is applied by setting `a` and `b`,
waiting 1 ns of simulated time so Verilator evaluates the logic, and reading
`s` (testplan, "Harness"). The driver and the lane packing are shared with
fp16_mul (src/common/dv/env/clockless.py, lanes.py).

- `fp16_add` target: one pair per step, `apply_single`.
- `fp16_add_wide` target: 1024 lanes per step, `run_wide_set`. Lane l takes
  bits [16l+15 : 16l] of the wrapper's `a`, `b` and `s`. The pairs are
  shuffled with the run's seed, so which lane a pair lands in changes with
  the seed.

`check` is the testplan's comparison ("The NaN comparison"): `s` must equal
both expected values, NumPy's (NaN as 0x7E00) and the reference model's. It
fails the test with the first mismatches, the seed and the rerun command.
"""
import numpy as np

import clockless
from clockless import MAX_REPORT, rerun, rng, seed  # noqa: F401
from fadd import class_counts, compare, u16
from lanes import shuffled  # noqa: F401
from selfcheck import worked_case_check
from spec_tables import check_counts


def start(dut, target, test):
    """Before the first vector: both oracles' worked-case check, so a broken
    oracle fails loudly instead of agreeing with broken RTL."""
    bad = worked_case_check()
    assert not bad, "the oracles fail their worked-case check:\n  " + "\n  ".join(bad)
    dut._log.info("oracle worked-case check: ok; seed %d; rerun: %s",
                  seed(), rerun(target, test))


async def apply_single(dut, a, b):
    """Apply each pair in turn on the single-lane toplevel; return s."""
    return await clockless.apply_single(dut, a, b, "s")


def fail(dut, target, test, msg, lines=()):
    """Fail the test with the seed, the rerun line and up to MAX_REPORT lines."""
    lines = list(lines)[:MAX_REPORT]
    msg = (f"{msg}; seed {seed()}; rerun: {rerun(target, test)}"
           + ("\n  " + "\n  ".join(lines) if lines else ""))
    dut._log.error(msg)
    raise AssertionError(msg)


def pair(a, b, s, i):
    return f"a=0x{int(a[i]):04X} b=0x{int(b[i]):04X} s=0x{int(s[i]):04X}"


def check(dut, target, test, a, b, s, lane=None, what="", expected=None):
    """The NaN comparison: s equals NumPy's sum (a NaN as 0x7E00) and the
    reference model's, bit for bit. Also, when given, `expected` (a third
    expected value: the spec's own s column) must equal s."""
    bad, exp_np, exp_model, raw = compare(a, b, s)
    if expected is not None:
        bad = bad | (u16(expected) != u16(s))
    n_bad = int(bad.sum())
    dut._log.info("%s%d pairs checked, %d mismatches", what and what + ": ", len(a), n_bad)
    if n_bad:
        lines = []
        for i in np.flatnonzero(bad)[:MAX_REPORT]:
            line = (f"{pair(a, b, s, i)} expected=0x{int(exp_np[i]):04X} "
                    f"model=0x{int(exp_model[i]):04X} (NumPy raw 0x{int(raw[i]):04X})")
            if expected is not None:
                line += f" spec s=0x{int(expected[i]):04X}"
            if lane is not None:
                line += f" lane={int(lane[i])}"
            lines.append(line)
        fail(dut, target, test, f"{what or test}: {n_bad} of {len(a)} pairs mismatch", lines)
    disagree = exp_np != exp_model
    if disagree.any():
        fail(dut, target, test, f"{what or test}: the two oracles disagree on "
             f"{int(disagree.sum())} pairs (an oracle bug)",
             [f"a=0x{int(a[i]):04X} b=0x{int(b[i]):04X} NumPy 0x{int(exp_np[i]):04X} "
              f"model 0x{int(exp_model[i]):04X}" for i in np.flatnonzero(disagree)])


def check_rule(dut, target, test, a, b, s, bad, rule, lane=None):
    """Fail the test if any pair breaks `rule`, a check made apart from the
    oracles (bad: a boolean mask over the pairs)."""
    n_bad = int(np.sum(bad))
    dut._log.info("%s: %d pairs checked, %d break it", rule, len(a), n_bad)
    if n_bad:
        fail(dut, target, test, f"{rule}: {n_bad} of {len(a)} pairs break it",
             [pair(a, b, s, i) + (f" lane={int(lane[i])}" if lane is not None else "")
              for i in np.flatnonzero(bad)])


def check_swapped(dut, target, test, a, b, s):
    """[FADD-10] inside a set that holds each pair's swap: for every pair,
    s(a, b) equals s(b, a), bit for bit, with no oracle. Returns the count
    of pairs compared."""
    key = (u16(a).astype(np.int64) << 16) | u16(b).astype(np.int64)
    swap = (u16(b).astype(np.int64) << 16) | u16(a).astype(np.int64)
    order = np.argsort(key, kind="stable")
    pos = np.searchsorted(key[order], swap)
    pos = np.minimum(pos, len(key) - 1)
    found = key[order][pos] == swap
    assert found.all(), f"{int((~found).sum())} pairs have no swap in the set"
    other = s[order][pos]
    check_rule(dut, target, test, a, b, s, other != s,
               "[FADD-10] s(a, b) = s(b, a)")
    return len(a)


async def run_wide_set(dut, target, test, a, b, what):
    """A whole set on the wide wrapper: shuffle the pairs over the steps and
    lanes with the run's seed, apply, check every pair, and return (s, lane)
    in the set's own order."""
    s, lane = await clockless.apply_wide_shuffled(dut, a, b, "s")
    check(dut, target, test, a, b, s, lane=lane, what=what)
    return s, lane


def log_lanes(dut, what, a, b, s, lane, idx):
    """Log the lane each picked pair landed in, for finding it on a waveform."""
    for i in idx:
        dut._log.info("%s: %s lane %d", what, pair(a, b, s, i), int(lane[i]))


def check_class_counts(set_name, s, want=None):
    """The result classes of a spec set equal fadd_check.out's (or `want`)."""
    got = class_counts(s)
    want = want or check_counts()[set_name]["classes"]
    assert got == want, f"{set_name} result classes {got}, fadd_check.out {want}"
