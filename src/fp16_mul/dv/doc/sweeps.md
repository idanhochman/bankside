# test_sweep and test_swapped, and the regression

Owner: DV. Shows that the weighted random sweeps apply what the testplan
says, that their own stimulus check can fail, and the regression of both
fp16_mul targets. Covers: [FMUL-6], [FMUL-7], [FMUL-8] (`test_sweep`),
[FMUL-10] (`test_swapped`), VER-4's weighted random sweep. Testplan:
[`../README.md`](../README.md), "Sweeps".

All runs on this page are at commit `7a2e941`, on the merged RTL. Commands
are from the repo root.

[FMUL-6]: ../../doc/README.md#the-result
[FMUL-7]: ../../doc/README.md#the-result
[FMUL-8]: ../../doc/README.md#the-result
[FMUL-10]: ../../doc/README.md#the-result

## What the tests do

`test_sweep` draws 2¹⁸ pairs per seed (`stimulus.sweep_pairs`):

1. each operand by class: 20% any pattern, 40% normal, 15% subnormal, 10% an
   exponent field 0 … 30 with one of C2's 12 edge values of *m*, 5% each ±0,
   ±Inf and NaN (random sign and payload);
2. then 20% of the pairs are replaced by constructed ones: half are a random
   finite `a` with one of the 4 patterns nearest 65520/`a`, 2⁻¹⁴/`a` or
   2⁻²⁵/`a`; half are a tie from `test_ties`' families with `a`'s exponent
   moved where the product stays a tie.

Before the first vector, the test checks its **own stimulus**, from the
oracle's expected results: at least 1% in each of the five classes and in
each sign of the four non-NaN classes, and at least 0.5% exact ties
(an integer tie detector, `fp16.exact_tie`, independent of NumPy). Then the
pairs are applied one at a time, 1 ns each, and every `p` is checked against
the oracle with the NaN rule. Each pair is also counted in coverage bins
(class and sign of the result; ties rounded up or down), which `regress`
adds up over the seeds.

`test_swapped` takes 2¹⁷ pairs of the same draws and applies each as
(`a`, `b`) and at once as (`b`, `a`). The two `p` must be equal bit for bit,
with no oracle involved, and both must match the oracle.

### Toy example

Seed 5 of `test_sweep` logs its shares before applying anything:

```
stimulus shares: zero 12.59%, +zero 6.35%, -zero 6.24%, subnormal 16.12%, +subnormal 8.10%,
-subnormal 8.03%, normal 47.92%, +normal 23.89%, -normal 24.03%, Inf 14.23%, +Inf 7.13%,
-Inf 7.10%, NaN 9.13%, exact tie 10.92%
```

Every share is above its floor, so the vectors are applied. The waveform
below shows the first of them.

## Waveform

![The first sweep vectors on a, b and p](img/sweep.png)

*Figure 1: `test_sweep`, seed 5, the first 10 of 262144 vectors, 1 ns each;
`p` is checked at the end of each. Markers sit on the classes the weighting
is there to reach, listed below. Source:
[sweep.waves.yaml](img/sweep.waves.yaml), at commit `7a2e941`:
`src/common/util/opendv run fp16_mul:test_sweep --seed 5`.*

- A, 1 ns: 0x1100 × 0x0332, a normal by a subnormal, about 2.98 · 10⁻⁸,
  underflows to +0 ([FMUL-7]).
- B, 5 ns: −Inf × 84.75 is −Inf, 0xFC00 ([FMUL-5], [FMUL-6]).
- C, 7 ns: +0 × a negative normal is −0, 0x8000 ([FMUL-5], [FMUL-6]).
- D, 10 ns: a normal by a negative subnormal, about −2.85 · 10⁻⁹, underflows
  to −0, keeping its sign ([FMUL-6]).
- E, 12 ns: −2.959 × a subnormal is −6.1024 · 10⁻⁵, just below 2⁻¹⁴ in
  magnitude, and rounds up to the smallest normal, −2⁻¹⁴ = 0x8400
  ([FMUL-7]).

## The check can fail

A throwaway project in `dv/sim/scratch/` (git-ignored, deleted after) ran the
real `test_sweep` with its weighting replaced by uniform draws only and no
constructed pairs, on the real RTL. It **fails** before applying a vector:

```
AssertionError: the sweep's stimulus misses its class floors: +zero 0.68% < 1.0%, -zero 0.68% < 1.0%, exact tie 0.27% < 0.5%
```

A plain uniform sweep would check ±0 results and ties far less often than
the plan asks. The floors are on the *results*: dropping only the subnormal
operand draw does **not** trip them (subnormal results stay at about 16%,
from normal × normal products), which is why the testplan's review-page
row was changed to this case.

`test_swapped`'s comparison is a plain bit-for-bit equality of two `p`
arrays; the wide target's `test_specials` makes the same comparison on all
of C1, and the [worked-cases page](worked_cases.md) shows the oracle side
failing.

## Results

The sign-off regression, 20 seeds per test on both targets, is on
[regression.md](regression.md) (#74). Below is #86's first run of the
tests on the RTL, 8 seeds, kept for the record.

```
src/common/util/opendv regress fp16_mul fp16_mul_wide --master-seed 86
```

at commit `7a2e941`, 4 workers, opendv 0.1.4: **96/96 runs pass**.

| Target | Test | Seeds | Passed | Pairs per seed |
|---|---|---|---|---|
| `fp16_mul` | `test_ports` | 8 | 8/8 | 1 |
| | `test_worked_cases` | 8 | 8/8 | 86 |
| | `test_class_matrix` | 8 | 8/8 | 676 |
| | `test_ties` | 8 | 8/8 | 6919 |
| | `test_no_state` | 8 | 8/8 | 1376 vectors |
| | `test_sweep` | 8 | 8/8 | 262144 |
| | `test_swapped` | 8 | 8/8 | 131072, both orders |
| `fp16_mul_wide` | `test_specials` | 8 | 8/8 | 1703936 |
| | `test_nan_classes` | 8 | 8/8 | 4251588 |
| | `test_exponent_grid` | 8 | 8/8 | 276768 |
| | `test_subnormals` | 8 | 8/8 | 190278 |
| | `test_bounds` | 8 | 8/8 | 301048 |

The seeds are derived from the master seed; `--master-seed 86` replays them
all. The sweep's coverage bins, added over its 8 seeds (2097152 pairs):

| Result | Pairs | | Result | Pairs |
|---|---|---|---|---|
| +zero | 132831 | | −zero | 132276 |
| +subnormal | 169163 | | −subnormal | 169069 |
| +normal | 501662 | | −normal | 500182 |
| +Inf | 149641 | | −Inf | 149666 |
| NaN | 192662 | | | |
| tie rounded up | 133422 | | tie rounded down | 93678 |

Run time alone, on this host: `test_sweep` about 25 s of simulation (37 s
with start-up) per seed, `test_swapped` about 28 s, the wide tests 15 to 30 s
each. This regression took 768 s on 4 workers while other runs shared the
host; the same regression just before a refactor that changed no behaviour
(`7a2e941`, the lane packing moved to `env/lanes.py`) took 360 s, and also
passed 96/96.
