# test_sweep, test_swapped, and the regression

Owner: DV. Shows that the random sweeps draw what the testplan asks for, that
their stimulus check would catch a draw that drifts, what the coverage bins
counted, and the regression of both fp16_add targets that this PR ran.

Covers: [FADD-7], [FADD-6], [FADD-8] and VER-4's weighted random sweep
(`test_sweep`); [FADD-10] (`test_swapped`). Testplan:
[`../README.md`](../README.md), "Sweeps".

All runs on this page are at commit `fca8171`, on the merged RTL, opendv
0.1.4. Commands are from the repo root.

[FADD-6]: ../../doc/README.md#the-result
[FADD-7]: ../../doc/README.md#the-result
[FADD-8]: ../../doc/README.md#the-result
[FADD-10]: ../../doc/README.md#the-result

## What the tests do

**The draws** (`stimulus.sweep_pairs`, seeded from the run's seed). Each
operand is drawn by class: any of the 65536 patterns 20%; normal 40%;
subnormal 15%; *e* 0 … 30 with C2's 12 edge values of *m* 10%; ±0, ±Inf and
NaN (random sign and payload) 5% each. Then 25% of the pairs are replaced by
a pair constructed for the adder, a quarter each:

| Construction | In the code | What it reaches |
|---|---|---|
| a random finite *a* (0x0000 … 0x7BFF), *b* one of the 5 patterns nearest −*a*, one random sign flip for both | `constructed_cancellation` | exact zero sums, deep cancellation, subnormal results |
| a random *a* ≥ 16 (0x4C00 … 0x7BFF, the *a* that have an overflow bound), *b* one of the 4 patterns nearest 65520 − *a*, one random sign | `constructed_overflow` | ±Inf and ±65504 at the bound |
| a tie of C5's same-sign or opposite-sign family, both operands moved by one random number of binades *k* where both stay normal, one random sign | `constructed_ties` | ties at every exponent |
| a random finite non-zero *a*, *b* with a random *m* 11 to 15 binades below (a subnormal or zero when the field would drop below 1), random signs | `constructed_sticky` | the sticky bit, the widest alignments, inexact float32 sums |

The testplan's "a random finite *a*" for the overflow construction is read
as the *a* that have a bound: for *a* < 16, 65520 − *a* is above 65504 and
C4 has no overflow pair for it.

**`test_sweep`**, 2¹⁸ pairs per seed (`+N=<pairs>` changes it):

1. **Before the first vector**, its own stimulus, from the reference model's
   results: at least 1% in each of the five classes, in each sign of
   subnormal, normal and Inf, and in +0; at least 0.02% −0; at least 0.5%
   exact ties; at least 5% inexact float32 sums. The run logs the shares.
2. Every result against both oracles.
3. Every pair counted in the coverage bins (`env/fadd_coverage.py`, written
   to `coverage.yml`): the result's class and sign; ties rounded up and
   down; effective addition or subtraction; the alignment distance *d*
   (0 … 13, 14 and more); inexact float32 sums.

**`test_swapped`**, 2¹⁷ pairs per seed: each pair applied as (*a*, *b*) and
then (*b*, *a*); the two `s` compared with each other bit for bit, with no
oracle, then all 2¹⁸ vectors against both oracles.

## Waveform

![The first vectors of test_sweep](img/sweep.png)

*Figure 1: `test_sweep`, seed 5, the first 13 vectors of 262144, each
checked at the end of its 1 ns. The first one, at 0 ns, is applied at
power-up and checked like any other ([FADD-3](../../doc/README.md#behaviour)).
A: −Inf + a normal, −Inf. B: 0x50EE + 0x7BFE (39.4 + 65472), rounds to 65504
(0x7BFF), below the overflow bound. C: 0x82D2 + 0x8053, two negative
subnormals, exact: 0x8325. The vector at 10 ns, 0x0B90 + 0x80CF, is a
subtraction of a subnormal from a normal. Source:
[sweep.waves.yaml](img/sweep.waves.yaml), at commit `fca8171`:
`src/common/util/opendv run fp16_add:test_sweep --seed 5`.*

## The check can fail

[`sweeps_toy.py`](sweeps_toy.py) computes the floors as `test_sweep` does,
on its real draws and on uniform draws over all 2³² pairs (no class weights,
no constructed pairs):

```
$ .venv/bin/python src/fp16_add/dv/doc/sweeps_toy.py
test_sweep's draws, seed 1: 262144 pairs
   zero 1.46%, subnormal 4.68%, normal 75.23%, Inf 10.37%, NaN 8.26%, +zero 1.41%, -zero 0.05%, +subnormal 2.36%, -subnormal 2.32%, +normal 37.52%, -normal 37.71%, +Inf 5.17%, -Inf 5.20%, exact tie 9.47%, inexact float32 sum 18.30%
   every floor met
uniform draws, seed 1: 262144 pairs
   zero 0.00%, subnormal 0.31%, normal 93.30%, Inf 0.20%, NaN 6.19%, +zero 0.00%, -zero 0.00%, +subnormal 0.16%, -subnormal 0.15%, +normal 46.70%, -normal 46.60%, +Inf 0.10%, -Inf 0.10%, exact tie 4.96%, inexact float32 sum 26.49%
   FAIL: the sweep's stimulus misses its floors: zero 0.001% < 1.00%, subnormal 0.314% < 1.00%, Inf 0.199% < 1.00%, +zero 0.001% < 1.00%, -zero 0.000% < 0.02%, +subnormal 0.163% < 1.00%, -subnormal 0.151% < 1.00%, +Inf 0.102% < 1.00%, -Inf 0.097% < 1.00%
```

So uniform draws would almost never give a zero, a subnormal or an Inf, and
the test refuses to start on them. Over 40 seeds of the real draws (a run of
the same code while the env was written), the smallest shares were: zero
1.41%, +0 1.36%, −0 0.039%, ±subnormal 2.29%, ±Inf 5.07%, ties 9.3%,
inexact float32 sums 18.1%: every floor holds with a margin.

`test_swapped`'s own check, s(a, b) = s(b, a), is the same comparison that
`test_specials`, `test_nan_classes`, `test_subnormals` and `test_zero_sums`
make inside their sets; the [zero sums page](zero_sums.md#the-check-can-fail)
shows a stub that breaks it.

## Results

The sign-off regression, 20 seeds per test on both targets, is on
[regression.md](regression.md) (#78). Below is #87's first run of the
tests on the RTL, 8 seeds, kept for the record.

```
src/common/util/opendv regress fp16_add fp16_add_wide --master-seed 87
```

at commit `fca8171` (the tests and env; later commits on the branch change
only `dv/doc/`), opendv 0.1.4 (Verilator 5.052, cocotb 2.1.0), 4 workers,
from the repo root. **112 of 112 runs pass**, in 1124 s. The same command
replays the same seeds. The wall times below were taken while the
self-check's `--exhaustive` run shared the host, so they are slower than an
idle host would give.

| Target | Test | Passed | Pairs per seed | Wall time, 8 runs summed |
|---|---|---|---|---|
| `fp16_add` | `test_ports` | 8/8 | 1 | 67 s |
| | `test_worked_cases` | 8/8 | 98 | 76 s |
| | `test_class_matrix` | 8/8 | 676 | 70 s |
| | `test_zero_sums` | 8/8 | 63490 | 134 s |
| | `test_no_state` | 8/8 | 1568 vectors | 80 s |
| | `test_sweep` | 8/8 | 262144 | 1008 s |
| | `test_swapped` | 8/8 | 131072, both orders | 733 s |
| `fp16_add_wide` | `test_specials` | 8/8 | 1703936 | 142 s |
| | `test_nan_classes` | 8/8 | 4251590 | 960 s |
| | `test_exponent_grid` | 8/8 | 276768 | 95 s |
| | `test_subnormals` | 8/8 | 4376394 | 350 s |
| | `test_ties` | 8/8 | 2363389 | 432 s |
| | `test_bounds` | 8/8 | 412656 | 110 s |
| | `test_double_rounding` | 8/8 | 417804 | 98 s |

The sweep's coverage bins, added by `regress` over its 8 seeds
(`regress/<timestamp>/fp16_add/merged_coverage.yml`), 2097152 pairs. All
29 bins are hit:

| Result | Pairs | | Result | Pairs |
|---|---|---|---|---|
| +zero | 29407 | | −zero | 1002 |
| +subnormal | 49248 | | −subnormal | 49295 |
| +normal | 788821 | | −normal | 788651 |
| +Inf | 108316 | | −Inf | 108045 |
| NaN | 174367 | | | |
| tie rounded up | 98924 | | tie rounded down | 99132 |
| effective addition | 890843 | | effective subtraction | 889054 |
| inexact float32 sum | 381526 | | | |

| *d* | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| pairs | 247374 | 121906 | 126092 | 98345 | 84788 | 76772 | 71764 | 69701 |

| *d* | 8 | 9 | 10 | 11 | 12 | 13 | ≥ 14 |
|---|---|---|---|---|---|---|---|
| pairs | 67222 | 65144 | 62650 | 77290 | 62016 | 59049 | 489784 |

The dashboard's coverage line reads `over 8 of 56 run(s) (48 excluded:
failed/errored ...)`: the 48 are the passing runs of the six tests that
write no coverage file, not failures (all 56 passed).

Lint at the same commit: `opendv lint fp16_add` and `opendv lint
fp16_add_wide` are both clean ([ports_lint.md](ports_lint.md)).
