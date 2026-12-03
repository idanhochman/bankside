# test_class_matrix and test_no_state

Owner: DV. Shows that the two directed sets that had no page of their own
work on the RTL. Each has a check that doesn't rest on either oracle, and
this page shows that check failing when it should.

Covers: [FADD-3], [FADD-4], [FADD-5], [FADD-6], [FADD-8], [FADD-11] (no
clock, no state). Testplan: [`../README.md`](../README.md), "Directed
tests".

All runs on this page are at commit `07f0c58`, on the merged RTL. That
commit changes only the targets' seed count and a docstring; the tests, the
env and the RTL are as on `main` at `970fbab`. Commands are from the repo
root.

[FADD-3]: ../../doc/README.md#behaviour
[FADD-4]: ../../doc/README.md#operand-classes
[FADD-5]: ../../doc/README.md#the-result
[FADD-6]: ../../doc/README.md#the-result
[FADD-8]: ../../doc/README.md#the-result
[FADD-11]: ../../doc/README.md#timing

## What the tests share

Both use the harness of the [worked-cases page](worked_cases.md): the
oracles' 49-row self-check before the first vector, then each vector set on
`a` and `b`, 1 ns of simulated time, and `s` read at the end of that 1 ns.
Every `s` is compared with NumPy and with DV's integer model under the [NaN
rule](../README.md#the-nan-comparison). The seed only shuffles the order of
a fixed set. The first vector of every run is applied at power-up (time 0)
and checked like any other.

On top of the oracles, each test has a second check:

| Test | Pairs | Second check, without either oracle |
|---|---|---|
| `test_class_matrix` | 676: 13 operands × both signs, every ordered pair | the [FADD-5] table and the [FADD-6] sign, coded from the spec's tables with no arithmetic (`fadd.fadd5`): where the table fixes the bits (a zero, Inf or NaN operand, x + (−x)), `s` must equal them; elsewhere `s` must have the sign of the larger magnitude and be neither zero nor NaN |
| `test_no_state` | 49 worked pairs × 16 predecessors = 784 two-vector sequences, 1568 vectors | each worked pair gives the same `s` after every predecessor |

## Waveforms

### test_class_matrix

![The first class-matrix vectors on a, b and s](img/class_matrix_a.png)

*Figure 1: `test_class_matrix`, seed 3, the first 9 of 676 vectors.
power-up, 0 ns: +Inf + +Inf = +Inf, the first vector, at power-up. zero op,
1 ns: the largest subnormal 0x03FF + −0 gives 0x03FF bit for bit ([FADD-5],
not flushed, [FADD-4]). NaN, 2 ns: −0x03FF + qNaN 0x7E00 = 0x7E00
([FADD-8]). At 3 ns two subnormals sum to the normal 0x0554, exactly. At
4 ns qNaN 0x7FFF + −Inf = 0x7E00, the payload dropped. sign, 6 ns: −2⁻¹⁴
(0x8400) + 341 · 2⁻²⁴ (0x0155) = −683 · 2⁻²⁴ (0x82AB), the sign of the
larger magnitude ([FADD-6]). −Inf, 7 ns: −Inf + −Inf = −Inf. 65504, 8 ns:
65504 + 2⁻²⁴ stays 65504 (0x7BFF), far below the overflow bound. Source:
[class_matrix_a.waves.yaml](img/class_matrix_a.waves.yaml), at commit
`07f0c58`: `src/common/util/opendv run fp16_add:test_class_matrix --seed 3`.*

![Inf - Inf in the class matrix](img/class_matrix_b.png)

*Figure 2: the same run, 412 to 418 ns. Inf − Inf, 415 ns: +Inf + −Inf
gives 0x7E00 ([FADD-5], [FADD-8]); NumPy gives 0xFE00 here, ANEMOS 0x7FFF.
The vectors before it are NaN operands, so `s` stays 0x7E00 from 412 ns.
The other order, −Inf + +Inf, comes at 630 ns. Source:
[class_matrix_b.waves.yaml](img/class_matrix_b.waves.yaml), same run.*

### test_no_state

![Worked cases #13 and #39 after different predecessors](img/no_state.png)

*Figure 3: `test_no_state`, seed 3, the first 10 of 1568 vectors. They come
in pairs: a predecessor at an even time, then a worked pair at the next odd
time. power-up, 0 ns: the first vector, 65504 + 65504, applied at power-up,
gives +Inf. #13, 1 ns and 3 ns: worked case #13, 1 + (−2) = −1 (0xBC00),
after that overflow and after the widest alignment #20 (0x7BFF + 0x0001).
#39, 8 ns and 9 ns: worked case #39, +Inf + −0 = +Inf, after itself (the
16th predecessor), so `a` and `b` don't change at 9 ns. The test asserts
that each worked pair's 16 sequences all give the same `s` ([FADD-3]), and
that it equals both oracles. Source:
[no_state.waves.yaml](img/no_state.waves.yaml), at commit `07f0c58`:
`src/common/util/opendv run fp16_add:test_no_state --seed 3`.*

## The check can fail

Each run below is a throwaway opendv project in `dv/sim/scratch/`
(git-ignored, deleted after), with the root project's power-up settings and
a copy of the real test. The copy changes one thing, given here in full so
it can be rebuilt. All at seed 7, `--no-waves`.

### test_class_matrix: a wrong expected table

The copy (target `fadd_cm_bad`, toplevel the real `fp16_add`) changes its
expected table so that Inf − Inf is the first operand's Inf, a misreading of
[FADD-5] (it is invalid, a NaN, and [FADD-8] makes it 0x7E00):

```python
    want, sign = fadd5(a, b)
    # DELIBERATE: the expected table says Inf - Inf is the first operand's Inf
    # (it is invalid, 0x7E00, [FADD-5], [FADD-8]).
    from fadd import INF
    ii = (classify(a) == INF) & (classify(b) == INF) & ((a ^ b) == 0x8000)
    want = np.where(ii, a.astype(np.int64), want)
```

The oracle comparison passes (the RTL is right). The table check **fails**
on the set's two Inf − Inf pairs:

```
AssertionError: the [FADD-5] table and [FADD-6] sign: 2 of 676 pairs break it; seed 7; rerun: src/common/util/opendv run fadd_cm_bad:test_class_matrix --seed 7
  a=0xFC00 b=0x7C00 s=0x7E00
  a=0x7C00 b=0xFC00 s=0x7E00
```

So the table check compares `s` with its own table, not with an oracle's.

### test_no_state: a latch

A stub toplevel (target `fadd_latch`) puts a latch after the real
`fp16_add`: while `a` is a zero, `s` holds whatever it held before.

```systemverilog
module fadd_latch (input logic [15:0] a, input logic [15:0] b, output logic [15:0] s);
  logic [15:0] s_now;
  fp16_add u_add (.a(a), .b(b), .s(s_now));
  always_latch if (a[14:0] != 15'd0) s = s_now;
endmodule
```

Its filelist is `-F ../../../../rtl/fp16_add.f` and `fadd_latch.sv`. The
stub is lint-clean (`opendv lint fadd_latch`): the latch is declared, so
only a test can catch it. The real `test_no_state` **fails**, 244 of 1568
vectors:

```
AssertionError: 784 sequences: 244 of 1568 pairs mismatch; seed 7; rerun: src/common/util/opendv run fadd_latch:test_no_state --seed 7
  a=0x0000 b=0x8000 s=0x647D expected=0x0000 model=0x0000 (NumPy raw 0x0000)
  a=0x8000 b=0x0001 s=0x7C00 expected=0x0001 model=0x0001 (NumPy raw 0x0001)
  a=0x0000 b=0x0000 s=0x1000 expected=0x0000 model=0x0000 (NumPy raw 0x0000)
  ...
```

The first line is the run's first vector, at 0 ns: the waves of the same
run (waves on) show `s` = 0x647D there, the latch's random power-up value
([TOP-ARCH-9], [VER-15]). The power-up check is what catches it.

A second copy, `test_no_state_alone`, with the oracle comparison replaced
by `pass`, shows that the [FADD-3] check alone catches the latch too:

```
AssertionError: [FADD-3] worked case #30 gives ['0x1', '0x1000', '0x3c02', '0x5554', '0x67ff', '0x7bff', '0x7c00', '0x7e00', '0xfc00'] depending on the vector before it; seed 7; rerun: src/common/util/opendv run fadd_latch:test_no_state_alone --seed 7
```

Worked case #30 is +0 + +0: with `a` a zero, the latch shows whatever the
predecessor left.

**Lint and latches.** The same latch written by mistake, `always_comb if
(a[14:0] != 15'd0) s = s_now;`, fails `opendv lint fadd_latch` with
`%Warning-LATCH: ... Latch inferred for signal 's'`. So lint catches an
accidental latch, and `test_no_state` the declared one, as #74 found for
`fp16_mul`.

## Results

In the 20-seed regression on [regression.md](regression.md): 20 of 20
seeds pass for both tests.

[TOP-ARCH-9]: ../../../top/doc/theory_of_operation.md#register-files
[VER-15]: ../../../top/dv/README.md#simulation-runs-and-power-up-values
