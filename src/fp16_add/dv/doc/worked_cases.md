# test_worked_cases, the two oracles and the NaN rule

Owner: DV. Shows that `test_worked_cases`, and the two oracles that every
fp16_add test checks against, work, and that the testplan's [NaN
comparison](../README.md#the-nan-comparison) catches a NaN with the wrong bits.

Covers: [FADD-5], [FADD-6], [FADD-7], [FADD-8], [FADD-10] (every row in both
orders, #48 against #49). Testplan: [`../README.md`](../README.md), "Directed
tests" and "The oracle".

All runs on this page are at commit `fca8171` (the tests and env), on the
merged RTL, opendv 0.1.4. Commands are from the repo root.

[FADD-5]: ../../doc/README.md#the-result
[FADD-6]: ../../doc/README.md#the-result
[FADD-7]: ../../doc/README.md#the-result
[FADD-8]: ../../doc/README.md#the-result
[FADD-10]: ../../doc/README.md#the-result

## What the test does

1. **Before the first vector**, both oracles are checked against the spec's
   49 worked cases and its six double-rounding rows (`harness.start`, which
   runs `selfcheck.worked_case_check`). A broken oracle fails here, before it
   can agree with broken RTL.
2. **Stimulus**: the 49 rows of the spec's [worked-case
   table](../../doc/README.md#worked-cases), read from the spec's own text
   (`env/spec_tables.py`, through the shared
   [`spec_md.py`](../../../common/dv/env/spec_md.py)), each in the given order
   and swapped: 98 vectors, shuffled by the seed. The run logs the order.
3. **Apply**: `a` and `b` are set, 1 ns of simulated time passes, `s` is read
   (no clock exists, [FADD-1](../../doc/README.md#ports)).
4. **Check** (`harness.check`): every `s` must equal **three** expected
   values: NumPy `float16` (a NaN replaced by 0x7E00), DV's integer reference
   model (`env/fadd.py`, which gives 0x7E00 itself), and the spec's literal
   `s` column. Each row's two orders, and #48 against #49, must give one and
   the same `s`.

## Waveform

![Worked cases #42, #5 and #18 on a, b and s](img/worked_cases_a.png)

*Figure 1: `test_worked_cases`, seed 5, vectors 56 to 61 of 98. Each vector
holds for 1 ns; `s` is read at the end of it, just before the next one, and
that is where it is checked. A: #42, +Inf + −Inf, invalid: `s` = 0x7E00, where
NumPy gives 0xFE00 and ANEMOS 0x7FFF ([FADD-8]). B: #5, 0x3C01 + 0x1000, a tie
between *m* = 1 and *m* = 2: up to even, 0x3C02 ([FADD-7]). C: #18, 65504 +
65504, overflow to +Inf, 0x7C00. Source:
[worked_cases_a.waves.yaml](img/worked_cases_a.waves.yaml), at commit
`fca8171`: `src/common/util/opendv run fp16_add:test_worked_cases --seed 5`.*

![Worked cases #44 and #15 on a, b and s](img/worked_cases_b.png)

*Figure 2: the same run, vectors 93 to 96. A: #44, sNaN 0x7C01 + 1: `s` =
0x7E00, not quietened into 0x7E01 as NumPy and ANEMOS do. B: #15, 65504 + 16 =
65520 exactly, the tie between 65504 (odd *m*) and 2¹⁶: to even, past the
largest finite, so +Inf. The vector between them is #4 swapped, 2⁻¹¹ + 1, a
tie down to 0x3C00. (#33, (−0) + (−0) = −0, is vector 97, the last one; it is
shown on the [zero sums page](zero_sums.md).) Source:
[worked_cases_b.waves.yaml](img/worked_cases_b.waves.yaml), same run.*

## The check can fail

Each run below is a throwaway opendv project in `dv/sim/scratch/` (git-ignored,
deleted after). It imports the real test function and changes one thing, so
the opendv `rerun:` line it prints names the real target; the scratch
project's own target is given in brackets.

**One expected bit flipped** (`flip`). A copy of the table with #5's `s`
changed from 0x3C02 to 0x3C03, on the real RTL. FAIL, on both orders of #5:

```
49 worked cases, both orders: 2 of 98 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_add:test_worked_cases --seed 1
  a=0x3C01 b=0x1000 s=0x3C02 expected=0x3C02 model=0x3C02 (NumPy raw 0x3C02) spec s=0x3C03
  a=0x1000 b=0x3C01 s=0x3C02 expected=0x3C02 model=0x3C02 (NumPy raw 0x3C02) spec s=0x3C03
```

**A NaN with the wrong bits** (`nanstub`). A stub toplevel that wraps the real
`fp16_add` and gives 0x7FFF, ANEMOS's NaN, for +Inf + −Inf (#42, and #43
swapped), everything else unchanged:

- with the testplan's rule loosened to a class match (a NaN expected, any
  NaN accepted), the 49 cases in both orders **pass**: `loosened rule: 0
  mismatches; #42 s = 0x7FFF`;
- the real `test_worked_cases` **fails**:

  ```
  49 worked cases, both orders: 2 of 98 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_add:test_worked_cases --seed 1
    a=0x7C00 b=0xFC00 s=0x7FFF expected=0x7E00 model=0x7E00 (NumPy raw 0xFE00) spec s=0x7E00
    a=0x7C00 b=0xFC00 s=0x7FFF expected=0x7E00 model=0x7E00 (NumPy raw 0xFE00) spec s=0x7E00
  ```

So the expected NaN is 0x7E00 bit for bit, not NumPy's bits and not the NaN
class.

## The oracles' self-check, with no RTL

```
.venv/bin/python src/fp16_add/dv/env/selfcheck.py
```

It checks both oracles against the 49 worked cases (`s`, both orders; the
NumPy column against NumPy's raw bits; the exact-sum column against the
model's exact sum) and D1 to D6; the stimulus builders C1 to C5 and C7
against `fadd_check.out`'s pair, result-class, tie and inexact-float32
counts; the testplan's own sets and counts; and the reference model against
NumPy on every set the tests apply. At `fca8171` it prints `ok` on every
line and `PASS` (about 80 s); the [ties page](ties.md#the-self-check-and-the-testplans-counts)
lists the counts it recomputes. `--exhaustive` adds the model against NumPy
on all 2³² pairs; it has not completed yet (see the [ties
page](ties.md#the-self-check-and-the-testplans-counts)).

**It can fail.** The [ties page](ties.md#the-check-can-fail) shows the model
with ties rounded away from zero failing it on 393216 pairs.

## Results

| Run | Seed | Result |
|---|---|---|
| the waveform run | 5 | pass |
| one expected bit flipped (`flip`) | 1 | fail, as it should |
| 0x7FFF stub, loosened rule / real rule (`nanstub`) | 1 | pass / fail, as they should |
| `test_worked_cases` in the PR's regression | 8 seeds | see [sweeps.md](sweeps.md#results) |
