# The wide harness: fp16_mul_wide and the structured sets

Owner: DV. Shows that the 1024-lane target applies every pair of a set,
checks each lane on its own, and catches a wiring slip. Covers, through the
five tests on this target: [FMUL-4], [FMUL-5], [FMUL-6], [FMUL-7],
[FMUL-8], [FMUL-10] (C1 in both orders), VER-4's every-NaN-class check.
Testplan: [`../README.md`](../README.md), "Harness" and "Directed tests".

All runs on this page are at commit `7a2e941`, on the merged RTL. Commands
are from the repo root.

[FMUL-4]: ../../doc/README.md#operand-classes
[FMUL-5]: ../../doc/README.md#the-result
[FMUL-6]: ../../doc/README.md#the-result
[FMUL-7]: ../../doc/README.md#the-result
[FMUL-8]: ../../doc/README.md#the-result
[FMUL-10]: ../../doc/README.md#the-result

## Why a second target

The structured sets are 6.7M pairs. One pair per nanosecond on the
single-lane toplevel would take minutes per seed; the wrapper
[`../wide/fp16_mul_wide.sv`](../wide/fp16_mul_wide.sv) instantiates 1024
`fp16_mul` lanes, so each step applies 1024 pairs. Lane *l* is
`g_lane[l].u_mul` and takes bits `[16l+15 : 16l]` of the wrapper's `a`, `b`
and `p`. The wrapper's own ports are 16384 bits wide.

| Test | Set | Pairs | Steps of 1024 |
|---|---|---|---|
| `test_specials` | C1, both orders; also `p(s, y)` = `p(y, s)` | 1703936 | 1664 |
| `test_nan_classes` | every NaN × 16 operands both orders, every NaN × every NaN | 4251588 | 4152 |
| `test_exponent_grid` | C2 | 276768 | 271 |
| `test_subnormals` | C3 | 190278 | 186 |
| `test_bounds` | C4 | 301048 | 294 |

Every test checks each pair against the oracle with the NaN rule. C1 to C4
also check that the result classes of the RTL's `p` equal the counts the
spec prints in `fmul_check.out`.

## Toy example

[`wide_toy.py`](wide_toy.py) runs four pairs through the same code the tests
use ([`lanes.py`](../../../common/dv/env/lanes.py), shared with fp16_add
since #87, and `env/fp16.py`). The tests do this with 1024 lanes
and thousands of steps; here one step carries four pairs and 1020 lanes of
0 × 0. The `p` is made up: the expected values with lanes 1 and 2 crossed,
what a wrapper with two lanes swapped would give.

```
$ .venv/bin/python src/fp16_mul/dv/doc/wide_toy.py
pairs:      0x3C01*0x3E00  0x5FE0*0x5810  0x0001*0x3800  0x7C01*0x3C00
order:      pair 0 -> lane 0  pair 2 -> lane 1  pair 1 -> lane 2  pair 3 -> lane 3
packed a:   ...0x7C015FE000013C01  (low 64 bits, lane 0 rightmost)
packed b:   ...0x3C00581038003E00
expected:   lane 0 0x3E02  lane 1 0x0000  lane 2 0x7C00  lane 3 0x7E00   (NumPy raw: 0x3E02 0x0000 0x7C00 0x7E01)
packed p:   ...0x7E0000007C003E02
lane 0: a=0x3C01 b=0x3E00 p=0x3E02 expected=0x3E02  ok
lane 1: a=0x0001 b=0x3800 p=0x7C00 expected=0x0000  MISMATCH
lane 2: a=0x5FE0 b=0x5810 p=0x0000 expected=0x7C00  MISMATCH
lane 3: a=0x7C01 b=0x3C00 p=0x7E00 expected=0x7E00  ok
```

1. **Shuffle**: the seed puts the pairs in a random order; pair *i* of the
   shuffled list goes to lane *i* mod 1024 of step *i* div 1024. In a test,
   the generator is drawn from the run's seed, so a failing lane replays.
2. **Pack**: lane *l*'s 16 bits sit at bits `[16l+15 : 16l]`, lane 0 at the
   bottom: worked case #5's `a`, 0x3C01, is the last four hex digits.
3. **Oracle**: NumPy's product per lane, a NaN replaced by 0x7E00 (lane 3:
   NumPy gives 0x7E01, the expected value is 0x7E00).
4. **Check**: the packed `p` is unpacked and each lane compared with its own
   expected value. A crossed pair of lanes shows as mismatches on exactly
   those lanes, each naming its lane.

## Waveform

![Lanes 3 and 7 of the wrapper over the first steps of test_subnormals](img/wide_lanes.png)

*Figure 1: `test_subnormals`, seed 5, steps 0 to 7 of 186, one step per
nanosecond. The top three rows are lane 3's `g_lane[3].u_mul.a`, `.b` and
`.p`; the bottom three are lane 7's (GTKWave shows only the last part of a
name). Each lane gets its own pair at every step, chosen by the seed's
shuffle, and all 1024 lanes are checked at the end of the step. A, step 1:
lane 3, 0x80DA (−218 · 2⁻²⁴, a subnormal) × 0xBBFF (−0.9995) gives
the positive subnormal 0x00DA (218 · 2⁻²⁴) ([FMUL-6], [FMUL-7]). B, step 2: lane 7, 0x0291 × 0x0D55, about
1.27 · 10⁻⁸, underflows to 0. C, step 6: lane 3 gives the subnormal 0x0208
and lane 7 the subnormal 0x0002, both from two negative operands. Source:
[wide_lanes.waves.yaml](img/wide_lanes.waves.yaml), at commit `7a2e941`:
`src/common/util/opendv run fp16_mul_wide:test_subnormals --seed 5`.*

## The check can fail

A throwaway project in `dv/sim/scratch/` (git-ignored, deleted after) built
a copy of the wrapper in which lanes 3 and 7 drive each other's `p` slice,
and ran the real `test_subnormals` on it. It **fails**, with every mismatch
in lane 3 or 7:

```
C3: 364 of 190278 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_mul_wide:test_subnormals --seed 1
  a=0x000C b=0x47FF p=0x4089 expected=0x0060 (NumPy raw 0x0060) lane=7
  a=0x0017 b=0x1000 p=0x1D84 expected=0x0000 (NumPy raw 0x0000) lane=7
  a=0x001A b=0x4C00 p=0x0996 expected=0x01A0 (NumPy raw 0x01A0) lane=7
  a=0x0029 b=0x5FFF p=0x173D expected=0x151F (NumPy raw 0x151F) lane=3
  a=0x0030 b=0x5FFF p=0x000C expected=0x15FF (NumPy raw 0x15FF) lane=3
  ...
```

364 and not all 372 of the pairs in those two lanes: where the two lanes'
pairs happen to have the same product, the swap can't show. Every lane
gets its own operands, so a wiring slip can only add mismatches, never hide
an RTL bug.

## Results

From `src/common/util/opendv regress fp16_mul fp16_mul_wide --master-seed 86`
at `7a2e941`: all five tests pass on all 8 seeds (40/40). Details on the
[sweeps page](sweeps.md#results).

The sign-off regression, `src/common/util/opendv regress fp16_mul fp16_mul_wide
--seeds 20 --master-seed 74` (#74), passes all five tests on all 20 seeds: see
[regression.md](regression.md).
