# test_zero_sums: every zero result, and the sign of zero

Owner: DV. Shows that `test_zero_sums` applies every pair of the 2³² whose
exact sum is zero, and that it catches a design that gives −0 where [FADD-6]
asks for +0.

Covers: [FADD-6] (+0 for every exact zero sum except (−0) + (−0)), [FADD-5]
(a zero operand plus a zero), [FADD-10] (the set holds each pair's swap).
Testplan: [`../README.md`](../README.md), "Directed tests".

All runs on this page are at commit `fca8171`, on the merged RTL, opendv
0.1.4. Commands are from the repo root.

[FADD-5]: ../../doc/README.md#the-result
[FADD-6]: ../../doc/README.md#the-result
[FADD-10]: ../../doc/README.md#the-result

## What the test does

1. **Stimulus** (`stimulus.zero_sums`): x + (−x) for every finite non-zero x
   of either sign (2 × 31743 = 63486 pairs, so both (x, −x) and (−x, x)), and
   the four pairs of ±0: 63490 pairs, shuffled by the seed. [FADD-7] says no
   non-zero sum rounds to zero, so these are all the zero results there are;
   the spec counts 63490 over the 2³² pairs.
2. **Check**, beyond both oracles: `s` is 0x0000 on every pair except
   (0x8000, 0x8000), where it is 0x8000; exactly 63489 +0 and one −0; and
   s(a, b) = s(b, a) for every pair, by looking up each pair's swap in the set.

## Waveform

![x + (-x) and (-0) + (-0) on a, b and s](img/zero_sums.png)

*Figure 1: `test_zero_sums`, seed 5, vectors 36026 to 36033 of 63490. Each
vector holds for 1 ns and is checked at its end. A: 0x92EE + 0x12EE, a
negative x first: +0. B: (−0) + (−0), the one pair whose sum is −0, 0x8000.
C: 0xAE25 + 0x2E25: +0 again. The vectors around them are x + (−x) of both
signs and sizes (0x79DD is 47008; 0x04E2 is a normal near 2⁻¹⁴). Source:
[zero_sums.waves.yaml](img/zero_sums.waves.yaml), at commit `fca8171`:
`src/common/util/opendv run fp16_add:test_zero_sums --seed 5`.*

## The check can fail

A throwaway opendv project in `dv/sim/scratch/` (git-ignored, deleted after),
target `zerostub`: a toplevel that wraps the real `fp16_add` and gives −0
(0x8000) when the first operand is negative, finite and non-zero and the
second is its negation, the sign IEEE 754 gives x + (−x) under
round-toward-−∞. It runs the real `test_zero_sums` (so the `rerun:` line
names the real target). FAIL, on exactly the 31743 pairs with a negative
first operand:

```
every zero sum: 31743 of 63490 pairs mismatch; seed 1; rerun: src/common/util/opendv run fp16_add:test_zero_sums --seed 1
  a=0x8E25 b=0x0E25 s=0x8000 expected=0x0000 model=0x0000 (NumPy raw 0x0000)
  a=0xA593 b=0x2593 s=0x8000 expected=0x0000 model=0x0000 (NumPy raw 0x0000)
  a=0xC755 b=0x4755 s=0x8000 expected=0x0000 model=0x0000 (NumPy raw 0x0000)
  ...
```

The stub also breaks [FADD-10] (s(−x, x) = −0 but s(x, −x) = +0), which the
swap check would report next; the oracle comparison fails first.

## Results

| Run | Seed | Result |
|---|---|---|
| the waveform run | 5 | pass: 63490 pairs, 63489 +0, one −0, every swap equal |
| −0 stub (`zerostub`) | 1 | fail, as it should |
| `test_zero_sums` in the PR's regression | 8 seeds | see [sweeps.md](sweeps.md#results) |
