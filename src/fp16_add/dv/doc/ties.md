# test_ties and the reference model

Owner: DV. Shows how DV's reference model rounds (a toy trace of one tie
through its integer steps), that `test_ties` applies 2.36M real ties of four
families, and that a model or a design that rounds ties away from zero is
caught.

Covers: [FADD-7] (one rounding, ties to even *m*), [FADD-6] (the negated
and opposite-sign families). Testplan: [`../README.md`](../README.md), "The
oracle" and "Directed tests".

All runs on this page are at commit `fca8171`, opendv 0.1.4. Commands are
from the repo root.

[FADD-6]: ../../doc/README.md#the-result
[FADD-7]: ../../doc/README.md#the-result

## The reference model

`env/fadd.py`, `model(a, b)`, written from [FADD-5] to [FADD-8] alone, on
NumPy integer arrays (never `float16`):

1. Each finite operand's value as a signed count of 2⁻²⁴ units:
   *M* · 2^(*F* − 1), with *M* = (*e* ≠ 0) · 1024 + *m* and *F* = max(*e*, 1)
   (`units`). The sum *v* is exact in `int64` (|*v*| < 2⁴¹).
2. `round_units` on |*v*|: with *L* its bit length, the spacing *q* is
   2^max(*L* − 11, 0) units (1 unit, so exact, below 2⁻¹³; one binade's *q*
   above, as [FADD-7]'s table gives). *n* = |*v*| / *q* rounded down; the
   remainder against *q*/2 says below, above or a **tie**; a tie goes up only
   when *n* is odd (to even *m*). |*v*| ≥ 65520 · 2²⁴ units is Inf.
3. The sign of *v*; an exact zero sum is +0 unless both operands are −0
   ([FADD-6]); an Inf operand gives that Inf, Inf − Inf and any NaN 0x7E00
   ([FADD-5], [FADD-8]).

It also returns `tie` and `up` for every pair, which is how the tie families
are found and counted (no float arithmetic anywhere).

## Toy example

[`ties_toy.py`](ties_toy.py) traces worked case #5 through the model, then
swaps in a ties-away rounding (below):

```
$ .venv/bin/python src/fp16_add/dv/doc/ties_toy.py
1. Worked case #5, 0x3C01 + 0x1000, in units of 2^-24
   a = (1024 + 1) << (15 - 1) = 16793600      b = (1024 + 0) << (4 - 1) = 8192
   v = a + b = 16801792; bit length 25, so q = 2^14 units = 2^-10
   n = v >> 14 = 1025, remainder 8192 = q/2 = 8192: a tie; n is odd, so up
   R = (n + 1) << 14 = 16809984; s = 0x3C02 (m = 2, even); model says tie=True, up=True
```

## What the test does

1. **Stimulus** (`stimulus.ties`), every exact tie of four families, found
   by the model, each family's counts asserted before the first vector:
   - **C5**: *a* in [1, 2), *b* in [2⁻¹¹, 1), both positive: 786432 ties,
     393216 up and 393216 down (`fadd_check.out`'s counts, read at run time);
   - **C5 negated**: 786432, the same counts;
   - **C5 with *b* negative**: 786431 ties, 392959 rounding away from zero
     and 393472 toward it;
   - **the lowest binade with ties**: every *a* with *e* = 2, both signs,
     plus 0x0001 or 0x8001: 4094 ties of 4096 pairs (±2⁻¹³ ∓ 2⁻²⁴ are exact).

   2363389 pairs, 1024 lanes per step, shuffled by the seed.
2. **Check**: both oracles, and apart from them, every result's *m* is even
   (`s & 1 == 0`; 0 and Inf count as even).

## Waveform

![Six ties in lane 232 of the wide wrapper](img/ties.png)

*Figure 1: `test_ties`, seed 5, lane 232 of `fp16_add_wide`, steps 1393 to
1398 of 2308. Every pair in the set is a tie, so is every vector here; each
step's 1024 lanes are checked together at its end. A: 1 + (−1.5 · 2⁻¹¹), a
C5-family tie with *b* negative, half way between 1 − 2⁻¹¹ (*m* = 0x3FF, odd)
and 1 − 2⁻¹⁰ (*m* = 0x3FE, even): `s` = 0x3BFE, toward zero, to even. The
model says the vectors at 1393, 1395, 1397 and 1398 round up and the one at
1394 down; every `s` has an even *m*. The lane comes from the run's log
(`the first tie of each family: a=0x3C00 b=0x9200 s=0x3BFE lane 232`).
Source: [ties.waves.yaml](img/ties.waves.yaml), at commit `fca8171`:
`src/common/util/opendv run fp16_add_wide:test_ties --seed 5`.*

## The check can fail

The model switched to ties away from zero (in `ties_toy.py`, which patches
`round_units` for the run). Both the self-check's comparison with NumPy and
`test_ties`' even-*m* check catch it on C5, and the real model passes both:

```
2. The model with ties rounded away from zero
   the self-check, model against NumPy on C5's 786432 ties: 393216 differ  -> FAIL
     0x3C00 + 0x1000: model 0x3C01, NumPy 0x3C00
     0x3C00 + 0x1900: model 0x3C03, NumPy 0x3C02
     0x3C00 + 0x1C80: model 0x3C05, NumPy 0x3C04
   test_ties' even-m check on these results: 393216 odd  -> FAIL
   the real model: 0 differ, 0 odd  -> pass
```

The even-*m* check is applied to the RTL's `s` in the test, so a design that
rounds ties away fails it on the same 393216 C5 ties, whatever the oracles
say. (No RTL stub was run for this: building one that rounds only ties away
would mean writing a second adder.)

## The self-check and the testplan's counts

`.venv/bin/python src/fp16_add/dv/env/selfcheck.py` recomputes every count
the testplan took from #77's throwaway script, and every one holds (at
`fca8171`):

```
ok   C5: {'ties': 786432, 'up': 393216, 'down': 393216}
ok   C5 negated: {'ties': 786432, 'up': 393216, 'down': 393216} (testplan: C5's 786432)
ok   C5 with b negative: 786431 ties, 392959 away from zero, 393472 toward it (testplan: 786431, 392959, 393472)
ok   lowest-binade ties: 4094 of 4096 pairs (testplan: 4094; 2046 up, 2048 down)
ok   the two lowest-binade pairs that are not ties: (0x0800, 0x8001), (0x8800, 0x0001) (testplan: +-2^-13 -+ 2^-24, exact)
ok   every test_ties pair is an exact tie
ok   every test_ties result has an even m
ok   test_zero_sums: 63489 +0 and 1 -0, (0x8000, 0x8000) (testplan: 63489 and 1)
ok   every subnormal pair's model sum = |ma +- mb| with its sign (exact)
ok   the subnormal pairs' results: {'zero': 2046, 'subnormal': 3136518, 'normal': 1047552}, every zero +0 (testplan: ...)
ok   test_bounds: C4 half {'zero': 31744, 'subnormal': 43008, 'normal': 106490, 'Inf': 25086}; the negated half mirrors it, its zeros +0
ok   C7: 149248 pairs with an inexact float32 sum, so NumPy rounds twice on them
```

It also checks the model against NumPy on every set the tests apply (0
differ on each). `--exhaustive` adds the model against NumPy on all 2³²
pairs, with the spec's result counts. Its one run in #87 was stopped by
the host for lack of memory, while a regression was running beside it; run
alone in #78, it **passes**, 0 of 2³² pairs differ, with the spec's counts
([regression.md](regression.md#the-oracles-exhaustive-self-check)). The spec's own script ran the same comparison on all
2³² pairs with its own vectorised model; this one is DV's.

## Results

| Run | Seed | Result |
|---|---|---|
| `test_ties` once | 3, 5 | pass: 2363389 ties, 0 mismatches, 0 odd *m* |
| the model with ties away (`ties_toy.py`) | none | fails both checks, as it should |
| `test_ties` in the PR's regression | 8 seeds | see [sweeps.md](sweeps.md#results) |
