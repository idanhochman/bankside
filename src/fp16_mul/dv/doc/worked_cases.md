# test_worked_cases, the oracle and the NaN rule

Owner: DV. Shows that `test_worked_cases` and the oracle it shares with every
fp16_mul test work, and that the testplan's [NaN
comparison](../README.md#the-nan-comparison) catches a NaN with the wrong bits.

Covers: [FMUL-5], [FMUL-6], [FMUL-7], [FMUL-8], [FMUL-10] (#42 against #43,
and every row swapped). Testplan: [`../README.md`](../README.md), "Directed
tests" and "The oracle".

All runs on this page are at commit `7a2e941` (the tests and env), on the
merged RTL. Commands are from the repo root.

[FMUL-5]: ../../doc/README.md#the-result
[FMUL-6]: ../../doc/README.md#the-result
[FMUL-7]: ../../doc/README.md#the-result
[FMUL-8]: ../../doc/README.md#the-result
[FMUL-10]: ../../doc/README.md#the-result

## What the test does

1. **Before the first vector**, the oracle is checked against the spec's 43
   worked cases (`harness.start`, which runs `selfcheck.worked_case_check`).
   A broken oracle fails here, before it can agree with broken RTL.
2. **Stimulus**: the 43 rows of the spec's [worked-case
   table](../../doc/README.md#worked-cases), read from the spec's own text
   (`env/spec_tables.py`), each in the given order and swapped: 86 vectors,
   shuffled by the seed. The run logs the order.
3. **Apply**: `a` and `b` are set, 1 ns of simulated time passes, `p` is read
   (no clock exists, [FMUL-1]).
4. **Check**: every `p` must equal **both** the oracle (NumPy `float16`, a NaN
   replaced by 0x7E00) **and** the spec's literal `p` column. #42 and #43,
   in both orders, must give one and the same `p`.

## Waveform

![Four worked cases on a, b and p](img/worked_cases.png)

*Figure 1: `test_worked_cases`, seed 5, vectors 45 to 53 of 86. Each vector
holds for 1 ns; `p` is read at the end of it, just before the next one. A: #5,
0x3C01 × 0x3E00, a tie that rounds up to even, 0x3E02 ([FMUL-7]). B: #11
swapped, 0x5810 × 0x5FE0, exactly 65520, the tie that rounds to +Inf, 0x7C00.
C: #39, sNaN 0x7C01 × 1: `p` is 0x7E00, where NumPy gives 0x7E01 ([FMUL-8]).
D: #37 swapped, +0 × +Inf, invalid: 0x7E00. Source:
[worked_cases.waves.yaml](img/worked_cases.waves.yaml), at commit `7a2e941`:
`src/common/util/opendv run fp16_mul:test_worked_cases --seed 5`.*

## The check can fail

Each run below is a throwaway opendv project in `dv/sim/scratch/` (git-ignored,
deleted after), which imports the real test and changes one thing.

**One expected bit flipped.** A copy of the table with #5's `p` changed from
0x3E02 to 0x3E03, on the real RTL. FAIL, on both orders of #5:

```
43 worked cases, both orders: 2 of 86 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_mul:test_worked_cases --seed 1
  a=0x3C01 b=0x3E00 p=0x3E02 expected=0x3E02 (NumPy raw 0x3E02) spec p=0x3E03
  a=0x3E00 b=0x3C01 p=0x3E02 expected=0x3E02 (NumPy raw 0x3E02) spec p=0x3E03
```

**A NaN with the wrong bits.** A stub toplevel that wraps the real
`fp16_mul` and gives 0x7E01 for #39 (0x7C01 × 0x3C00), everything else
unchanged:

- with the testplan's rule loosened to a class match (a NaN expected, any
  NaN accepted), the 43 cases **pass**: `loosened rule: 0 mismatches; #39 p =
  0x7E01`. NumPy's own bits for #39 are 0x7E01 too, so comparing against
  NumPy's raw bits would also pass;
- the real `test_worked_cases` **fails**:

  ```
  43 worked cases, both orders: 1 of 86 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_mul:test_worked_cases --seed 1
    a=0x7C01 b=0x3C00 p=0x7E01 expected=0x7E00 (NumPy raw 0x7E01) spec p=0x7E00
  ```

So the expected NaN is 0x7E00 bit for bit, not NumPy's bits and not the NaN
class.

## The oracle's self-check, with no RTL

```
.venv/bin/python src/fp16_mul/dv/env/selfcheck.py
```

It checks the oracle against the 43 worked cases (their `p` column, and
NumPy's raw bits against the spec's NumPy column), the stimulus builders C1
to C5 against `fmul_check.out`'s pair, result-class and exact-tie counts,
and the sizes of the testplan's own sets. At `7a2e941` it prints `PASS` on
every line:

```
== 1. The oracle against the worked cases
ok   43 worked cases: the oracle = the p column (NaN as 0x7E00), NumPy's raw bits = the NumPy column
== 2. The structured sets against fmul_check.out
ok   C1: 1703936 pairs; results {'zero': 253952, 'Inf': 253952, 'NaN': 1196032}; exact ties 0
ok   C2: 276768 pairs; results {'zero': 5910, 'subnormal': 32454, 'normal': 201316, 'Inf': 37088}; exact ties 14968
ok   C3: 190278 pairs; results {'zero': 33758, 'subnormal': 67460, 'normal': 89060}; exact ties 2284
ok   C4: 301048 pairs; results {'zero': 27648, 'subnormal': 88539, 'normal': 151743, 'Inf': 33118}; exact ties 6404
ok   C5: {'ties': 3367, 'odd_below': 1692, 'even_below': 1675}
== 3. The testplan's sets
...
PASS
```

**It can fail.** With the oracle replaced by NumPy's raw bits (no NaN rule),
two checks fail: `FAIL 43 worked cases ...` and `FAIL every test_nan_classes
pair has the oracle's expected 0x7E00`. While the env was written, the C2
exact-tie count also caught a real bug in DV's own tie detector (it bounded
the signed product by 65520, so large negative products counted as ties:
16264 against the spec's 14968); it was fixed before any test ran.

## Results

| Run | Seeds | Result |
|---|---|---|
| `test_worked_cases` in the regression below | 8 | 8/8 pass |
| the waveform run | 5 | pass |
| one expected bit flipped | 1 | fail, as it should |
| 0x7E01 stub, loosened rule / real rule | 1 | pass / fail, as they should |

The regression: `src/common/util/opendv regress fp16_mul fp16_mul_wide
--master-seed 86` (see the [regression results](sweeps.md#results)).

The sign-off regression, `src/common/util/opendv regress fp16_mul fp16_mul_wide
--seeds 20 --master-seed 74` (#74), passes `test_worked_cases` on all 20 seeds: see
[regression.md](regression.md).
