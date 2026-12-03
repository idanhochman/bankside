# The fp16_add regression on the RTL

Owner: DV. The sign-off regression of both fp16_add targets on the merged
RTL ([VER-4] for the adder, #78): every test of the testplan, 20 seeds
each. What each test does, and a run where its check fails on purpose, are
on the test pages listed in [README.md](README.md).

[VER-4]: ../../../top/dv/README.md#fp16-units

## The run

```
src/common/util/opendv regress fp16_add fp16_add_wide --seeds 20 --master-seed 78
```

at commit `07f0c58` (the tests, env and RTL as on `main` at `970fbab`; that
commit sets the targets' seed count and fixes a docstring), opendv 0.1.4
(Verilator 5.052, cocotb 2.1.0), 4 workers, from the repo root, with
nothing else running. **280 of 280 runs pass**, in 2044 s. The same command
replays the same seeds (`--master-seed 78`); each run's seed and its
one-test `repro:` line are on the regression's dashboard. The run limit was
still 15 minutes then; the next commit lowers it to 10 (below), which no
run came near.

| Target | Test | Passed | Pairs per seed | Pairs over 20 seeds | Wall time per run (min / mean / max) |
|---|---|---|---|---|---|
| `fp16_add` | `test_ports` | 20/20 | 1 | 20 | 5.2 / 5.6 / 6.0 s |
| | `test_worked_cases` | 20/20 | 98 | 1960 | 6.1 / 7.5 / 11.9 s |
| | `test_class_matrix` | 20/20 | 676 | 13520 | 5.7 / 6.1 / 6.4 s |
| | `test_zero_sums` | 20/20 | 63490 | 1269800 | 11.3 / 11.8 / 12.5 s |
| | `test_no_state` | 20/20 | 1568 vectors | 31360 | 6.3 / 8.2 / 14.0 s |
| | `test_sweep` | 20/20 | 262144 | 5242880 | 81.6 / 86.3 / 88.8 s |
| | `test_swapped` | 20/20 | 131072, both orders | 2621440 | 60.8 / 63.5 / 65.8 s |
| `fp16_add_wide` | `test_specials` | 20/20 | 1703936 | 34078720 | 16.2 / 17.9 / 23.2 s |
| | `test_nan_classes` | 20/20 | 4251590 | 85031800 | 34.9 / 67.6 / 168.1 s |
| | `test_exponent_grid` | 20/20 | 276768 | 5535360 | 7.3 / 7.7 / 8.3 s |
| | `test_subnormals` | 20/20 | 4376394 | 87527880 | 39.5 / 41.9 / 49.4 s |
| | `test_ties` | 20/20 | 2363389 | 47267780 | 53.5 / 56.5 / 59.4 s |
| | `test_bounds` | 20/20 | 412656 | 8253120 | 8.2 / 8.5 / 9.2 s |
| | `test_double_rounding` | 20/20 | 417804 | 8356080 | 7.4 / 9.4 / 13.2 s |

Wall times include the simulator's start-up (about 5 s) and were taken with
4 runs sharing a 4-CPU, 4 GB host. `test_nan_classes` varies most (35 to
168 s); its largest arrays are the biggest of any test, and the slow runs
are likely those that shared the host's memory with another wide run (not
measured). The wide sets are the same pairs every seed, in a different
lane and step order; the sweeps draw new pairs every seed.

The sweep's coverage bins, added by `regress` over its 20 seeds
(`regress/<timestamp>/fp16_add/merged_coverage.yml`), 5242880 pairs. All
29 bins are hit:

| Result | Pairs | | Result | Pairs |
|---|---|---|---|---|
| +zero | 73516 | | −zero | 2435 |
| +subnormal | 123775 | | −subnormal | 123651 |
| +normal | 1972612 | | −normal | 1970862 |
| +Inf | 271074 | | −Inf | 270286 |
| NaN | 434669 | | | |
| tie rounded up | 249153 | | tie rounded down | 248068 |
| effective addition | 2227718 | | effective subtraction | 2223901 |
| inexact float32 sum | 952883 | | | |

| *d* | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| pairs | 619821 | 303770 | 316785 | 247057 | 211497 | 192531 | 180970 | 173840 |

| *d* | 8 | 9 | 10 | 11 | 12 | 13 | ≥ 14 |
|---|---|---|---|---|---|---|---|
| pairs | 167593 | 161974 | 158056 | 191416 | 155863 | 146595 | 1223851 |

The operation and *d* bins count the 4451619 pairs with two finite
operands; the other 791261 have a NaN or an Inf operand. The smallest bin
is −zero, 2435 pairs (0.046%): −0 is one pair in 2³², and the sweep's 5%
zero draw is what makes it reachable. The sweep's own floors (at least 1%
of each class and of each sign of subnormal, normal and Inf, and of +0;
0.02% −0; 0.5% exact ties; 5% inexact float32 sums) are checked in every
seed before it applies a vector, so those bins are hit in every seed
([sweeps.md](sweeps.md)).

The dashboard's coverage line reads `over 20 of 140 run(s) (120 excluded:
failed/errored ...)`: the 120 are the passing runs of the six tests that
write no coverage file, not failures.

Lint, on the same commit: `src/common/util/opendv lint fp16_add` and
`src/common/util/opendv lint fp16_add_wide` are both **clean** (the second
is the [FADD-1] port check, [ports_lint.md](ports_lint.md)).

[FADD-1]: ../../doc/README.md#ports

## The oracle's exhaustive self-check

```
.venv/bin/python src/fp16_add/dv/env/selfcheck.py --exhaustive
```

at commit `970fbab`, run on its own, with no regression on the host (it was
stopped for low memory in #87, when it shared the host with one). **PASS**:
checks 1 to 4 as in [worked_cases.md](worked_cases.md), and check 5, DV's
integer model against NumPy on all 2³² pairs, NaN as a class:

```
== 5. All 2^32 pairs: the model against NumPy, NaN as a class
ok   4294967296 pairs: model = NumPy, 0 differ
ok   result classes {'zero': 63490, 'subnormal': 12185254, 'normal': 4010090840, 'Inf': 8640514, 'NaN': 263987198}, -0 on 1 pair (the spec: {'zero': 63490, 'subnormal': 12185254, 'normal': 4010090840, 'Inf': 8640514, 'NaN': 263987198}, -0 on 1)
PASS
```

It took 1 h 26 min of wall time (54 min user, 31 min system) and peaked at
0.95 GB resident (`/usr/bin/time -v`). The selfcheck's docstring said about
15 minutes; it now gives these figures. This check is of the oracle, not
the RTL: it shows that the reference model the tests compare `s` with
agrees with NumPy everywhere, as the spec's own sweep found.

## Rates on the RTL, and the sizes chosen

The testplan's sizes were set from `fp16_mul`'s rates. Measured on the
adder's RTL, one run each on an idle host, `run --seed 1 --no-waves`:

| Target | Run | Pairs | Simulation time (cocotb's REAL TIME) | Rate | `fp16_mul`'s (#74) |
|---|---|---|---|---|---|
| `fp16_add` | `test_sweep` | 262144 | 48.0 s | 5460 pairs/s | 11000 |
| `fp16_add_wide` | `test_specials` | 1703936 | 7.4 s | 231000 pairs/s | 280000 |
| `fp16_add_wide` | `test_nan_classes` | 4251590 | 19.8 s | 215000 pairs/s | |

cocotb's REAL TIME covers the whole test: the simulation and the Python
around it (the two oracles, the floors, the coverage bins). The adder's
`test_sweep` costs about twice the multiplier's per pair; this page doesn't
split that between the simulator and the Python (not measured). The wide
target is about 40 times the single-lane rate.

The choices, made in #78 `[bankside]`:

- **Sweep sizes kept**: 2¹⁸ pairs per seed for `test_sweep`, 2¹⁷ for
  `test_swapped`. At 20 seeds that is 5.2M and 2.6M pairs, about 1.5 and
  1 minute per run. Every coverage bin is hit, the smallest (−zero) 2435
  times, and the floors hold in every seed. Weighed: doubling them (about
  50 more minutes of run time per regression, for twice the random pairs,
  with no bin near its floor); and moving the sweep onto the wide target
  (40 times the rate, but the testplan puts the random sweeps on the unit
  as its own toplevel, with no DV wrapper around it). Volume comes from the
  structured sets (13.8M pairs per seed), and `--seeds N` or `+N=<pairs>`
  scales the sweeps without a change to the tests.
- **1024 lanes kept**: the wide sets take 7 to 68 s per run on average,
  much of it start-up and the oracles; more lanes would save little and
  need more memory on a host where `test_nan_classes` already varies.
- **20 seeds per test by default** on both targets (`seeds: 20` in their
  `opendv.yaml`), the bar set by #78, so a plain `regress` of the module is
  the sign-off run. On a directed set, extra seeds give more vector orders
  and lane placements at 6 to 60 s each.
- **A 10-minute run limit** (`timeout: 10m`) on both targets, instead of the
  15 minutes #87 set: the longest run took 168 s, so a hang is stopped
  early with room for a slower host.
