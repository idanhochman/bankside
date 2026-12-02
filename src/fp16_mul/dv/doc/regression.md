# The fp16_mul regression on the RTL

Owner: DV. The sign-off regression of both fp16_mul targets on the merged
RTL ([VER-4] for the multiplier, #74): every test of the testplan, 20 seeds
each. What each test does, and a run where its check fails on purpose, are
on the test pages listed in [README.md](README.md).

[VER-4]: ../../../top/dv/README.md#fp16-units

## The run

```
src/common/util/opendv regress fp16_mul fp16_mul_wide --seeds 20 --master-seed 74
```

at commit `938a374` (the tests, env and RTL as on `main` at `935f7e5`; that
commit sets the targets' seed count and run limit), opendv 0.1.4 (Verilator
5.052, cocotb 2.1.0), 4 workers, from the repo root. **240 of 240 runs
pass**, in 999 s. The same command replays the same seeds
(`--master-seed 74`); each run's seed and its one-test `repro:` line are on
the regression's dashboard.

| Target | Test | Passed | Pairs per seed | Pairs over 20 seeds | Wall time per run (min / mean / max) |
|---|---|---|---|---|---|
| `fp16_mul` | `test_ports` | 20/20 | 1 | 20 | 5.0 / 5.7 / 6.4 s |
| | `test_worked_cases` | 20/20 | 86 | 1720 | 5.5 / 5.8 / 6.2 s |
| | `test_class_matrix` | 20/20 | 676 | 13520 | 5.4 / 5.7 / 6.0 s |
| | `test_ties` | 20/20 | 6919 | 138380 | 7.4 / 7.8 / 8.0 s |
| | `test_no_state` | 20/20 | 1376 vectors | 27520 | 6.0 / 6.5 / 7.2 s |
| | `test_sweep` | 20/20 | 262144 | 5242880 | 43.6 / 57.5 / 68.5 s |
| | `test_swapped` | 20/20 | 131072, both orders | 2621440 | 29.3 / 31.5 / 32.9 s |
| `fp16_mul_wide` | `test_specials` | 20/20 | 1703936 | 34078720 | 13.6 / 14.3 / 15.8 s |
| | `test_nan_classes` | 20/20 | 4251588 | 85031760 | 26.7 / 37.1 / 57.3 s |
| | `test_exponent_grid` | 20/20 | 276768 | 5535360 | 6.7 / 7.1 / 7.8 s |
| | `test_subnormals` | 20/20 | 190278 | 3805560 | 6.3 / 8.1 / 14.8 s |
| | `test_bounds` | 20/20 | 301048 | 6020960 | 6.7 / 7.2 / 7.6 s |

Wall times include the simulator's start-up (about 5 s) and were taken with
4 runs sharing the host. The wide sets are the same pairs every seed, in a
different lane and step order; the sweeps draw new pairs every seed.

The sweep's coverage bins, added by `regress` over its 20 seeds
(`regress/<timestamp>/fp16_mul/merged_coverage.yml`), 5242880 pairs:

| Result | Pairs | | Result | Pairs |
|---|---|---|---|---|
| +zero | 331556 | | −zero | 331354 |
| +subnormal | 423039 | | −subnormal | 422331 |
| +normal | 1252374 | | −normal | 1254051 |
| +Inf | 373433 | | −Inf | 374349 |
| NaN | 480393 | | | |
| tie rounded up | 334543 | | tie rounded down | 233699 |

All 11 bins are hit. The sweep's own floors (at least 1% of each class and
of each sign of the non-NaN classes, and 0.5% exact ties) are checked in
every seed before it applies a vector, so the nine class bins are hit in
every seed ([sweeps.md](sweeps.md)).

Lint, on the same commit: `src/common/util/opendv lint fp16_mul` and
`src/common/util/opendv lint fp16_mul_wide` are both **clean** (the second
is the [FMUL-1] port check, [ports_lint.md](ports_lint.md)).

[FMUL-1]: ../../doc/README.md#ports

## Rates on the RTL, and the sizes chosen

The testplan's sizes were set from a stub's rates (`p = a ^ b`). Measured on
the RTL, one run each on an idle host, `run --seed 1`:

| Target | Run | Pairs | Simulation time (cocotb's REAL TIME) | Rate | Stub's rate |
|---|---|---|---|---|---|
| `fp16_mul` | `test_sweep`, `--no-waves` | 262144 | 23.9 s | 11000 pairs/s | 13000 to 16000 |
| `fp16_mul` | `test_sweep`, waves on | 262144 | 25.4 s | 10300 pairs/s | |
| `fp16_mul_wide` | `test_specials`, `--no-waves` | 1703936 | 6.1 s | 280000 pairs/s | 520000 |
| `fp16_mul_wide` | `test_specials`, waves on | 1703936 | 26.6 s | 64000 pairs/s | |

The wide target is about 25 times the single-lane rate on the RTL (the
stub gave about 40). `test_sweep` runs longer than `test_swapped` for the
same number of vectors (57 s against 32 s in the regression) because it
also builds the constructed pairs, checks its floors and samples its
coverage bins.

The choices, made in #74 `[bankside]`:

- **Sweep sizes kept**: 2¹⁸ pairs per seed for `test_sweep`, 2¹⁷ for
  `test_swapped`. At 20 seeds that is 5.2M and 2.6M pairs in about a minute
  and half a minute per run. The weighted sweep's job is class mixes and
  vector orders on the real toplevel (testplan, "Why these sizes"); volume
  comes from the structured sets, and `--seeds N` scales it.
  Weighed: doubling them (one more minute per sweep run, for twice the
  random pairs; nothing in the class bins is near its floor), and moving
  the sweep onto the wide target (25 times the rate, but the testplan puts
  the random sweeps on the unit as its own toplevel, with no DV wrapper
  around it).
- **1024 lanes kept**: the wide sets take 6 to 37 s per run, mostly
  start-up and the oracle; more lanes would save seconds.
- **20 seeds per test by default** on both targets (`seeds: 20` in their
  `opendv.yaml`), the bar set by #74, so a plain `regress` of the module
  is the sign-off run. The directed sets cost about 6 s per seed, so their
  extra seeds (more vector orders and lane placements) are cheap.
- **A 10-minute run limit** (`timeout: 10m`) on both targets, instead of the
  default hour: the longest run took 69 s, so a hang is stopped early.

**Waves in `run`.** A `waves: false` in a target's `opendv.yaml`, or in a
test's own entry, doesn't stop `run` from dumping (tried on
`fp16_mul_wide:test_subnormals`: the run still says `waves on` and writes
`dump.fst`); it applies to `regress` only, as the sim skill says ("run
always dumps"). Only `run --no-waves` skips the dump. It matters little
here: the wide target's dumps are large (84 MB for `test_specials`) and
four times slower to write, but the review pages draw from them only on
small sets, and `regress`, where the time goes, has waves off.
