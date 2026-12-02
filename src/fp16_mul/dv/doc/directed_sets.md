# test_class_matrix, test_ties and test_no_state

Owner: DV. Shows that the three directed sets with an extra check of their
own work on the RTL. Each of them also has a check that doesn't rest on the
NumPy oracle, and this page shows that check failing when it should.

Covers: [FMUL-3], [FMUL-4], [FMUL-5], [FMUL-6], [FMUL-7], [FMUL-8],
[FMUL-11] (no clock, no state). Testplan: [`../README.md`](../README.md),
"Directed tests".

All runs on this page are at commit `938a374`, on the merged RTL. That commit
changes only the targets' seed count and run limit; the tests, the env and
the RTL are as on `main` at `935f7e5`. Commands are from the repo root.

[FMUL-3]: ../../doc/README.md#behaviour
[FMUL-4]: ../../doc/README.md#operand-classes
[FMUL-5]: ../../doc/README.md#the-result
[FMUL-6]: ../../doc/README.md#the-result
[FMUL-7]: ../../doc/README.md#the-result
[FMUL-8]: ../../doc/README.md#the-result
[FMUL-11]: ../../doc/README.md#timing

## What the tests share

All three use the harness of the [worked-cases page](worked_cases.md): the
oracle's 43-row self-check before the first vector, then each vector set on
`a` and `b`, 1 ns of simulated time, and `p` read. Every `p` is compared with
the oracle under the [NaN rule](../README.md#the-nan-comparison). The seed
only shuffles the order of a fixed set, so every seed applies the same pairs
in a different order. The first vector of every run is applied at power-up
(time 0) and checked like any other.

On top of the oracle, each test has a second check:

| Test | Pairs | Second check, without NumPy |
|---|---|---|
| `test_class_matrix` | 676: 13 operands × both signs, every ordered pair | the result's class and sign from the [FMUL-5] table and [FMUL-6], coded from the spec's tables (`fp16.fmul5_class`); a NaN must be 0x7E00 |
| `test_ties` | 6919 exact ties: C5's 3367, 2048 subnormal-range, 1504 at 65520 and 2⁻²⁵ | every result's *m* is even (0 and Inf count as even); the C5 split (1692 odd below, 1675 even below) and the bound-tie counts (352, 24) are asserted first |
| `test_no_state` | 43 worked pairs × 16 predecessors = 688 two-vector sequences | each worked pair gives the same `p` after every predecessor |

## Waveforms

### test_class_matrix

![The first class-matrix vectors on a, b and p](img/class_matrix.png)

*Figure 1: `test_class_matrix`, seed 3, the first 9 of 676 vectors, 1 ns
each; `p` is read at the end of each. power-up, 0 ns: the first vector,
+Inf × +Inf = +Inf, at power-up. −0, 1 ns: the largest subnormal × −0 = −0
([FMUL-5], [FMUL-6]). NaN, 2 ns: −subnormal × qNaN 0x7E00 = 0x7E00, sign 0
([FMUL-8]). +0, 3 ns: subnormal × subnormal underflows to +0. NaN, 4 ns:
qNaN 0x7FFF × −Inf = 0x7E00, the payload dropped. +Inf, 7 ns: −Inf × −Inf =
+Inf. The invalid case of the set, −0 × −Inf, comes later in this order, at
175 ns, and gives 0x7E00. Source:
[class_matrix.waves.yaml](img/class_matrix.waves.yaml), at commit `938a374`:
`src/common/util/opendv run fp16_mul:test_class_matrix --seed 3`.*

### test_ties

![The first ties on a, b and p](img/ties.png)

*Figure 2: `test_ties`, seed 3, the first 10 of 6919 vectors, every one an
exact tie. down, 0 ns: 0x3D68 × 0x3D40, a C5 tie whose *m* below is even,
stays at 0x3F18 ([FMUL-7]). 65520, 1 ns: 0x4955 × 0x6E00 is exactly 65520
and rounds to the even neighbour, +Inf (0x7C00). subn, 4 ns: 0x0015 × 0.5 is
10.5 units of 2⁻²⁴, a subnormal tie, rounded down to 10 (0x000A). up, 5 ns:
0x3E80 × 0x3C8C, a C5 tie whose *m* below is odd, rounds up to 0x3F64.
2^-25, 9 ns: 0xA000 × 0x0040 is exactly −2⁻²⁵, the tie between −0 and
−2⁻²⁴, rounded to −0 (0x8000) ([FMUL-6]). Every `p` here has an even *m*.
Source: [ties.waves.yaml](img/ties.waves.yaml), at commit `938a374`:
`src/common/util/opendv run fp16_mul:test_ties --seed 3`.*

### test_no_state

![Worked case #12 after three different predecessors](img/no_state.png)

*Figure 3: `test_no_state`, seed 3, the first 11 of 1376 vectors. They come
in pairs: a predecessor at an even time, then a worked pair at the next odd
time. power-up, 0 ns: the first vector of the run is an sNaN × 1, applied
at power-up, and gives 0x7E00. #12, 3 ns, 5 ns, 9 ns: worked case #12,
0x581C × 0x5FC9 = 65519.875, gives 0x7BFF after a tie (0x3C01 × 0x3E00),
after −Inf, and after itself. The test asserts that every one of #12's 16
sequences gives the same `p` ([FMUL-3]), and that it equals the oracle.
Source: [no_state.waves.yaml](img/no_state.waves.yaml), at commit `938a374`:
`src/common/util/opendv run fp16_mul:test_no_state --seed 3`.*

## The check can fail

Each run below is a throwaway opendv project in `dv/sim/scratch/`
(git-ignored, deleted after) with a copy of the real test. It changes one
thing, given here in full so that it can be rebuilt. All at seed 7.

### test_class_matrix: a wrong expected class

The copy changes its expected table so that 0 × Inf is Inf, a common
misreading of [FMUL-5] (it is invalid, a NaN), and runs on the real RTL. The
oracle comparison passes (the RTL is right). The class check **fails**, on
all 8 zero × Inf pairs:

```python
# DELIBERATE: the expected table says 0 x Inf is Inf (it is NaN, [FMUL-5]).
ca, cb = classify(a), classify(b)
zi = ((ca == ZERO) & (cb == INF)) | ((ca == INF) & (cb == ZERO))
want_cls = np.where(zi, INF, want_cls)
```

```
AssertionError: 8 pairs break the [FMUL-5]/[FMUL-6] tables:
  a=0xFC00 b=0x0000 p=0x7E00: [FMUL-5] class Inf, sign 0
  a=0x8000 b=0xFC00 p=0x7E00: [FMUL-5] class Inf, sign 0
  a=0x0000 b=0x7C00 p=0x7E00: [FMUL-5] class Inf, sign 0
  ...
```

So the class check compares with its own table, not with the oracle's.

### test_ties: ties rounded away from zero

A stub toplevel wraps the real `fp16_mul` and rounds the ties that RNE
rounds down to even *up* instead, where both operands and the result are
normal (round half away from zero):

```systemverilog
module fmul_away (input logic [15:0] a, input logic [15:0] b, output logic [15:0] p);
  logic [15:0] p_rne;
  logic [21:0] prod;
  logic tie, lsb, normal_ops, normal_p;
  fp16_mul u_mul (.a(a), .b(b), .p(p_rne));
  always_comb begin
    prod = 22'({1'b1, a[9:0]}) * 22'({1'b1, b[9:0]});
    normal_ops = a[14:10] != 5'd0 && a[14:10] != 5'd31 && b[14:10] != 5'd0 && b[14:10] != 5'd31;
    normal_p = p_rne[14:10] != 5'd0 && p_rne[14:10] != 5'd31;
    tie = prod[21] ? (prod[10] && prod[9:0] == 10'd0) : (prod[9] && prod[8:0] == 9'd0);
    lsb = prod[21] ? prod[11] : prod[10];   // the truncated m's last bit
    p = (normal_ops && normal_p && tie && !lsb) ? p_rne + 16'd1 : p_rne;
  end
endmodule
```

The real `test_ties` **fails** on 1675 ties, the number of C5's even-below
ties (the other families have a subnormal, zero or Inf result, which the
stub leaves alone):

```
ties: 1675 of 6919 pairs mismatch; seed 7; rerun: src/common/util/opendv run fmul_away:test_ties --seed 7
  a=0x3EC0 b=0x3FB0 p=0x427D expected=0x427C (NumPy raw 0x427C)
  a=0x3D13 b=0x3E00 p=0x3F9D expected=0x3F9C (NumPy raw 0x3F9C)
  a=0x3CC0 b=0x3CF8 p=0x3DE7 expected=0x3DE6 (NumPy raw 0x3DE6)
```

A second copy with the oracle comparison removed (`check(...)` replaced by
`pass`) shows the even-*m* check alone also catches it:

```
AssertionError: [FMUL-7] 1675 ties rounded to an odd m, e.g. 0x3D00 x 0x3CCA = 0x3DFD, 0x3F00 x 0x3D4C = 0x40A3, 0x3E00 x 0x3E66 = 0x40CD, ...
```

### test_no_state: a latch

A stub toplevel puts a latch after the real `fp16_mul`: while `a` is a zero,
`p` holds whatever it held before.

```systemverilog
module fmul_latch (input logic [15:0] a, input logic [15:0] b, output logic [15:0] p);
  logic [15:0] p_now;
  fp16_mul u_mul (.a(a), .b(b), .p(p_now));
  always_latch if (a[14:0] != 15'd0) p = p_now;
endmodule
```

The real `test_no_state` **fails**: 196 of 1376 vectors mismatch. The first
line is the run's first vector, 0 × +Inf at power-up, where the latch still
holds its random power-up value ([TOP-ARCH-9], [VER-15]):

```
688 sequences: 196 of 1376 pairs mismatch; seed 7; rerun: src/common/util/opendv run fmul_latch:test_no_state --seed 7
  a=0x0000 b=0x7C00 p=0xE597 expected=0x7E00 (NumPy raw 0xFE00)
  a=0x8000 b=0x3C00 p=0xC471 expected=0x8000 (NumPy raw 0x8000)
  a=0x8000 b=0x3C00 p=0xFC00 expected=0x8000 (NumPy raw 0x8000)
```

With the oracle comparison removed, the [FMUL-3] check alone fails too:

```
AssertionError: [FMUL-3] worked case #30 gives [0, 512, 1024, 15360, 15874, 31744, 32256, 32768, 50289, 64512] depending on the vector before it
```

**Lint and latches.** The testplan left open whether `opendv lint` catches
an inferred latch ([FMUL-3]). Tried on stubs: the `always_latch` above is
lint-**clean**, since the latch is declared. The same latch written by
mistake, `always_comb if (a[14:0] != 15'd0) p = p_now;`, gives
`%Warning-LATCH: Latch inferred for signal 'p'` and fails lint. So lint
catches an accidental latch, and `test_no_state` the deliberate one.

## Results

In the 20-seed regression on [regression.md](regression.md): 20 of 20 seeds
pass for each of the three tests.

[TOP-ARCH-9]: ../../../top/doc/theory_of_operation.md#register-files
[VER-15]: ../../../top/dv/README.md#simulation-runs-and-power-up-values
