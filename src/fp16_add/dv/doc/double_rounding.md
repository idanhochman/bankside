# test_double_rounding: D1 to D6 and C7

Owner: DV. Shows that `test_double_rounding` checks the spec's double-rounding
rows and the C7 pairs, where NumPy's float32 path really rounds twice, and
that a reference that rounds through a narrower intermediate fails D1, as the
spec's table predicts.

Covers: [FADD-7] (one rounding of the exact sum). Testplan:
[`../README.md`](../README.md), "The oracle" and "Directed tests"; spec:
[NumPy as a reference: double
rounding](../../doc/README.md#numpy-as-a-reference-double-rounding).

All runs on this page are at commit `fca8171`, opendv 0.1.4. Commands are
from the repo root.

[FADD-7]: ../../doc/README.md#the-result

## What the test does

1. **Stimulus**: D1 to D6, read from the spec's table
   (`spec_tables.double_rounding_rows`), in both orders (12); and C7
   (`stimulus.c7_double_rounding`): *a* with exponent field 14 to 30 and *m*
   in {0, 1, 0x200, 0x3FF}, against every *b* 13, 14 and 15 binades below,
   as +*b* and −*b* (417792). 417804 pairs, 1024 lanes per step, shuffled by
   the seed.
2. **Before the first vector**: C7 has exactly the spec's 149248 pairs with
   an inexact float32 sum (DV's `f32_inexact`: the float32 sum against the
   exact float64 sum), so NumPy does round twice on them.
3. **Check**: both oracles on every pair. D1 to D6: `s` = the table's `s`
   column, and on D1, the one row where the "through 12 bits" column
   differs, `s` is not that column. C7: the result classes equal
   `fadd_check.out`'s (normal 417792). The run logs the lane of each D row.

## Toy example: four references on D1 to D6

[`double_rounding_toy.py`](double_rounding_toy.py) runs the six rows through
the reference model (one rounding), NumPy (float32, then binary16), and a
deliberately wrong reference that rounds the exact sum to 12 significant bits
first:

```
$ .venv/bin/python src/fp16_add/dv/doc/double_rounding_toy.py
row  a       b       exact sum (2^-24 units)  float32 exact?  spec s  model   NumPy   12 bits  12 bits = spec?
D1   0x3C00  0x1001                 16785416            True  0x3C01  0x3C01  0x3C01  0x3C00   NO: FAIL
D2   0x3C00  0x0001                 16777217           False  0x3C00  0x3C00  0x3C00  0x3C00   yes
D3   0x7BFF  0x0001            1098974756865           False  0x7BFF  0x7BFF  0x7BFF  0x7BFF   yes
D4   0x4000  0x8001                 33554431           False  0x4000  0x4000  0x4000  0x4000   yes
D5   0x3C01  0x87FF                 16791553           False  0x3C01  0x3C01  0x3C01  0x3C01   yes
D6   0x3C00  0x8BFF                 16773122            True  0x3C00  0x3C00  0x3C00  0x3C00   yes
the 12-bit reference fails 1 row(s); it equals the spec's 'through 12 bits' column on 6 of 6
```

The "float32 exact?" column matches the spec's float32 column (exact on D1
and D6, a rounded value on D2 to D5); the self-check also compares the
float32 values themselves with the table.

## Waveform

![D1 in lane 578 of the wide wrapper](img/double_rounding_d1a.png)

*Figure 1: `test_double_rounding`, seed 5, lane 578 of `fp16_add_wide`, steps
368 to 373 of 409. A: D1, 0x3C00 + 0x1001 = 1 + 2⁻¹¹ + 2⁻²¹, just above the
tie at 1 + 2⁻¹¹: `s` = 0x3C01, where a 12-bit intermediate would give 0x3C00.
The other vectors are C7 pairs. The lane comes from the run's log (`D row:
a=0x3C00 b=0x1001 s=0x3C01 lane 578`). Source:
[double_rounding_d1a.waves.yaml](img/double_rounding_d1a.waves.yaml), at
commit `fca8171`: `src/common/util/opendv run fp16_add_wide:test_double_rounding --seed 5`.*

![D1 swapped in lane 770](img/double_rounding_d1b.png)

*Figure 2: the same run, lane 770, steps 188 to 193. A: D1 swapped, 0x1001 +
0x3C00: the same 0x3C01 ([FADD-10]). Source:
[double_rounding_d1b.waves.yaml](img/double_rounding_d1b.waves.yaml), same
run.*

## The check can fail

The 12-bit reference in the toy above, used as the expected value, fails D1
(0x3C00 against the RTL's and the spec's 0x3C01) and passes D2 to D6, exactly
as the spec's "through 12 bits" column says. In the test, the same fault in
the RTL fails twice on D1: against the `s` column, and against the explicit
"not the 12-bit result" check.

## Results

| Run | Seed | Result |
|---|---|---|
| `test_double_rounding` once | 3, 5 | pass: 417804 pairs, 0 mismatches |
| the 12-bit reference (`double_rounding_toy.py`) | none | fails D1 only, as the spec predicts |
| `test_double_rounding` in the PR's regression | 8 seeds | see [sweeps.md](sweeps.md#results) |
