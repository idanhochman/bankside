# The fp16_add_wide target

Owner: DV. Shows that the `fp16_add_wide` target, which runs the seven
structured-set tests (13.8M pairs per seed), checks each of its 1024 lanes on
its own, so a wiring fault in the wrapper shows up as mismatches and can't
hide a bug.

Covers the harness of `test_specials`, `test_nan_classes`,
`test_exponent_grid`, `test_subnormals`, `test_ties`, `test_bounds` and
`test_double_rounding`, and the [FADD-1] lint check (see
[ports_lint.md](ports_lint.md)). Testplan: [`../README.md`](../README.md),
"Harness".

All runs on this page are at commit `fca8171`, on the merged RTL, opendv
0.1.4. Commands are from the repo root.

[FADD-1]: ../../doc/README.md#ports

## The harness is fp16_mul's, moved unchanged

The wrapper [`../wide/fp16_add_wide.sv`](../wide/fp16_add_wide.sv) is
`fp16_mul_wide.sv` with `fp16_add` and `s` in place of `fp16_mul` and `p`:
lane *l* takes bits `[16l+15 : 16l]` of `a`, `b` and `s`. The code that
shuffles a set over the steps and lanes with the run's seed, packs each step
into one 16384-bit integer, applies it and unpacks the result is fp16_mul's,
moved to [`src/common/dv/env/`](../../../common/dv/env/) in #87
([`clockless.py`](../../../common/dv/env/clockless.py),
[`lanes.py`](../../../common/dv/env/lanes.py)) with the output port's name as
an argument. #87 replayed fp16_mul's sign-off regression after the move with
the same master seed (240 of 240 runs pass, the same coverage totals), so
fp16_mul's page [wide_harness.md](../../../fp16_mul/dv/doc/wide_harness.md),
with its toy trace of four pairs through the lanes, describes this code as it
is. Only the check differs: fp16_add's `harness.check` compares each lane's
`s` with both oracles, NumPy and the reference model.

Where each pair of interest lands is in the run's log: `test_double_rounding`
logs the lane of each of D1 to D6 and `test_ties` the lane of each family's
first tie. The [double-rounding page](double_rounding.md) and the [ties
page](ties.md) show those lanes on the waveform.

## The check can fail

A throwaway opendv project in `dv/sim/scratch/` (git-ignored, deleted after),
target `lanestub`: a copy of the wrapper in which lanes 3 and 7 drive each
other's slice of `s`, running the real `test_exponent_grid` (276768 pairs,
271 steps). FAIL:

```
C2: 542 of 276768 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_add_wide:test_exponent_grid --seed 1
  a=0x0000 b=0x4200 s=0x67FE expected=0x4200 model=0x4200 (NumPy raw 0x4200) lane=3
  a=0x00AA b=0x0200 s=0x47E8 expected=0x02AA model=0x02AA (NumPy raw 0x02AA) lane=7
  a=0x00AA b=0x0D55 s=0x6F02 expected=0x0D80 model=0x0D80 (NumPy raw 0x0D80) lane=7
  a=0x03FD b=0x6F00 s=0x5AAA expected=0x6F00 model=0x6F00 (NumPy raw 0x6F00) lane=7
  ...
```

542 = 2 × 271: every step's pair in lane 3 and in lane 7 got the other
lane's sum, and each one is reported with its lane. (The `rerun:` line names
the real target because the scratch project runs the real test.)

## Results

| Run | Seed | Result |
|---|---|---|
| every wide test once | 3 | 7/7 pass (13.8M pairs, 0 mismatches) |
| lanes 3 and 7 crossed (`lanestub`) | 1 | fail, as it should |
| the wide tests in the PR's regression | 8 seeds | see [sweeps.md](sweeps.md#results) |
