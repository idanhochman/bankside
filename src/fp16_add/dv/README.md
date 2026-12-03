# fp16_add: testplan

Owner: DV. Readers: everyone, except the designer while writing RTL.

This plan is written from the spec alone ([`../doc/README.md`](../doc/README.md),
with [`fadd_check.out`](../doc/examples/fadd_check.out)) and from [VER-4]. It
carries out VER-4 for the adder. It says what each test applies, what it
compares against, how many vectors it runs and why. The tests and the oracle
environment are written to this plan in #87, and run against the RTL in #78.
#87 ran them once on the merged RTL, 8 seeds, to check that they work: all
pass ([`doc/sweeps.md`](doc/sweeps.md#results)). #78 ran the sign-off
regression, 20 seeds per test on both targets: 280 of 280 runs pass
([`doc/regression.md`](doc/regression.md)). The Status column below is from
that run.

It follows the fp16_mul testplan ([`../../fp16_mul/dv/README.md`](../../fp16_mul/dv/README.md))
in format, harness and oracle, with the maintainer's decisions from #86:
no exhaustive 2³² run, per-test settings in `opendv.yaml`, totals across runs
in coverage bins.

Every requirement ID in `../doc/` appears in [Requirement
coverage](#requirement-coverage), with the tests that check it. A requirement
with no test is listed as uncovered, with the reason.

[VER-2]: ../../top/dv/README.md#anemos-kernel-translation-ver-2
[VER-4]: ../../top/dv/README.md#fp16-units
[VER-15]: ../../top/dv/README.md#simulation-runs-and-power-up-values
[TOP-FP-6]: ../../top/doc/theory_of_operation.md#fp16-arithmetic
[TOP-ARCH-9]: ../../top/doc/theory_of_operation.md#register-files
[FADD-1]: ../doc/README.md#ports
[FADD-2]: ../doc/README.md#ports
[FADD-3]: ../doc/README.md#behaviour
[FADD-4]: ../doc/README.md#operand-classes
[FADD-5]: ../doc/README.md#the-result
[FADD-6]: ../doc/README.md#the-result
[FADD-7]: ../doc/README.md#the-result
[FADD-8]: ../doc/README.md#the-result
[FADD-9]: ../doc/README.md#the-result
[FADD-10]: ../doc/README.md#the-result
[FADD-11]: ../doc/README.md#timing
[DP-17]: ../../pcu_datapath/doc/README.md#timing

## Requirement coverage

| Requirement | What it asks | Test(s) | Status |
|---|---|---|---|
| [FADD-1] | ports `a`, `b`, `s`, 16 bits each; no clock, reset, enable, rounding-mode, subtract or flag port; no parameters | `test_ports`; `opendv lint fp16_add_wide` (an extra, missing, mis-sized or mis-directed port fails it, [Harness](#harness)) | **pass**: `test_ports` 20/20, lint of both targets clean (20 seeds, [regression](doc/regression.md)). **No parameters** is uncovered, as for `fp16_mul`: lint doesn't catch a parameter, and cocotb shows a parameter and an internal `localparam` alike. Design review checks it; `test_ports` logs any constant handles it finds |
| [FADD-2] | 16 instances `g_lane[l].u_add` in `pcu_datapath`, lane slicing, either operand order | none here | **uncovered here**: the parent's connection. The `pcu_datapath` unit testplan (M4) and VER-16 at `top` check it. The operand-order freedom rests on [FADD-10], which is checked here |
| [FADD-3] | `s` is a function of `a` and `b` alone: no state, latch or memory; no X/Z out for 2-state inputs | `test_no_state`; every test checks its first vector at power-up and applies its vectors in an order shuffled by the seed; the `opendv lint` gate (an inferred latch is a LATCH warning; a declared `always_latch` is lint-clean and `test_no_state` catches it, [directed sets](doc/directed_sets.md#test_no_state-a-latch)) | **pass**: `test_no_state` 20/20, and the power-up first vector of all 280 runs (20 seeds, [regression](doc/regression.md)). **The X/Z part is uncovered**: Verilator is 2-state, so no simulation here can show an X or Z |
| [FADD-4] | five operand classes, by bits alone; subnormals not flushed; sNaN and qNaN alike, any payload | `test_class_matrix`, `test_specials`, `test_subnormals`, `test_nan_classes` | **pass**, 20/20 each (20 seeds, [regression](doc/regression.md)) |
| [FADD-5] | result by operand class, both orders; a zero operand gives the other bit for bit; finite + Inf is that Inf | `test_class_matrix`, `test_specials` (the table coded directly, on every pair), `test_worked_cases` (#30 to #49), `test_zero_sums` | **pass**, 20/20 each (20 seeds, [regression](doc/regression.md)) |
| [FADD-6] | sign of the larger operand; Inf's sign; an exact zero sum is +0 except (−0) + (−0) = −0; NaN sign 0 | `test_zero_sums` (every pair whose sum is zero, 63490), `test_class_matrix` (the sign rule coded directly), `test_bounds` and `test_ties` (negated halves), `test_worked_cases` (#13, #19, #26 to #36, #45), every oracle comparison (bit for bit) | **pass**: every test 20/20 (20 seeds, [regression](doc/regression.md)) |
| [FADD-7] | the exact sum rounded once, RNE, subnormal results exact, overflow at 65520 | `test_worked_cases` (#1 to #26), `test_ties`, `test_bounds`, `test_exponent_grid`, `test_subnormals`, `test_double_rounding`, `test_sweep` | **pass**, 20/20 each; 5.2M sweep pairs (20 seeds, [regression](doc/regression.md)) |
| [FADD-8] | every NaN result is exactly 0x7E00, for a NaN operand and for Inf − Inf | `test_nan_classes`, `test_specials`, `test_class_matrix`, `test_worked_cases` (#42 to #49); the [NaN rule](#the-nan-comparison) in every comparison | **pass**, 20/20 each (20 seeds, [regression](doc/regression.md)) |
| [FADD-9] | no flags or other outputs | `test_ports` and the lint check (`s` is the only output). That the result follows from [FADD-5] to [FADD-8] alone is shown by every result check | **pass**: `test_ports` 20/20, lint clean (20 seeds, [regression](doc/regression.md)) |
| [FADD-10] | `s(a, b)` = `s(b, a)` bit for bit, NaN and signed zeros included | `test_swapped` (no oracle: the two results compared with each other); inside `test_worked_cases` (every row both orders, #48 against #49), `test_specials`, `test_subnormals`, `test_nan_classes` and `test_zero_sums`, whose sets hold each pair's swap, so each result is also compared with its swap's | **pass**: `test_swapped` 20/20, 2.6M pairs both ways, and the five tests 20/20 (20 seeds, [regression](doc/regression.md)) |
| [FADD-11] | combinational; paths `a`, `b` to `s` only; fits the one-cycle accumulator loop on both paths | Every test reads `s` with no clock anywhere (none exists, [FADD-1]); `test_no_state` | **pass** for what simulation can show: no clock, `test_no_state` 20/20 (20 seeds, [regression](doc/regression.md)). **The delay is uncovered here**: it belongs to the M2 synthesis run on ASAP7 (designer, `syn/`) and to [DP-17]'s loop in `pcu_datapath` |
| [VER-4] | unit verified alone against NumPy `float16`: directed specials, a weighted random sweep, NaNs bit-exact against 0x7E00, every NaN operand class, Inf − Inf | all tests below | **pass** for `fp16_add`: all 14 tests, 20/20 each (20 seeds, [regression](doc/regression.md)). VER-4's 0 × Inf case is `fp16_mul`'s |

## Harness

The same harness as `fp16_mul`'s, which #86 ran on that unit's RTL (96 of 96
runs passed, opendv 0.1.4). `fp16_add` has no clock ([FADD-1]). A test sets
`a` and `b`, waits 1 ns of simulated time (`Timer(1, "ns")`) so that
Verilator evaluates the logic, and reads `s`. There is no clock, reset or
handshake anywhere in the testbench.

**Two opendv targets**, both instantiating the designer's `rtl/fp16_add.f`:

| Target | Toplevel | Where | For |
|---|---|---|---|
| `fp16_add` | `fp16_add` itself | `src/fp16_add/opendv.yaml`, tests in `dv/tests/` | the unit as the toplevel: ports, small directed sets, the random sweeps |
| `fp16_add_wide` | `fp16_add_wide`, a DV wrapper of 1024 instances | `src/fp16_add/dv/wide/` (`opendv.yaml`, the wrapper `.sv`, a filelist that pulls in `-F ../../rtl/fp16_add.f`), added to the root `opendv.yaml` in #87 | the structured sets (13.8M pairs per seed) and the [FADD-1] port check by lint |

The wrapper's ports are `a`, `b` and `s`, each 16 × 1024 bits. Instance *l*
takes bits `[16l+15 : 16l]` of each, connected by name as `.a()`, `.b()` and
`.s()` only. Every lane gets its own operands and is checked on its own, so a
wiring slip in the wrapper shows up as mismatches; it can't hide a bug.

The wrapper also checks [FADD-1] structurally: `opendv lint fp16_add_wide`
runs `verilator -Wall`, where the wrapper connects exactly `a`, `b` and `s`.
The fp16_mul plan's throwaway run (#73) and #86's review page showed on stubs
that an extra port (a clock or a flag), a missing port, a wrong width and a
wrong direction each fail that lint, and a parameter doesn't. #87 repeats it for the adder's stubs, including an extra `sub`
input.

**Rates.** Measured on the adder's RTL in #78, with no waves: 5460 pairs/s
on the single-lane toplevel (`test_sweep`, oracles and coverage included,
about half `fp16_mul`'s rate) and 215000 to 231000 pairs/s on the 1024-lane
wrapper, about 40 times as fast
([`doc/regression.md`](doc/regression.md#rates-on-the-rtl-and-the-sizes-chosen)).
The lane count stays at 1024.

**Shared code.** #87 reuses the fp16_mul env (#96). The parts both units use
unchanged (the clockless driver, the lane packing, the NaN rule, the reader
for the spec's tables) go in `src/common/dv/`, on each target's
`dv.pythonpath`, and fp16_mul's tests import them from there. What is
specific to the adder (its reference model, its stimulus builders, its
coverage bins) stays in `src/fp16_add/dv/env/`.

## The oracle

Two expected values for every vector, which must agree with each other and
with `s`:

- **NumPy `float16`**, as [VER-4] asks. The expected `s` is
  `(a.view(np.float16) + b.view(np.float16)).view(np.uint16)` on `uint16`
  arrays, under `np.errstate(all="ignore")`. NumPy adds in float32 and rounds
  twice. The spec proves that this second rounding never changes a binary16
  sum and swept it on all 2³² pairs, 1140785152 of which have an inexact
  float32 sum ([NumPy as a reference: double
  rounding](../doc/README.md#numpy-as-a-reference-double-rounding)). So NumPy
  is a valid oracle for every non-NaN sum.
- **DV's reference model**, written from [FADD-5] to [FADD-8] alone, in
  integers. The exact sum is formed in units of 2⁻²⁴ (it fits in an `int64`:
  at most 131008 · 2²⁴), rounded once to nearest, ties to even *m*, with
  |*v*| ≥ 65520 to Inf; zero signs by [FADD-6]; every NaN result 0x7E00. It
  is vectorised with NumPy integer arrays, never `float16`. This is the
  bankside reference model of the three checks in `dv.md`, and it does
  not rest on the double-rounding proof. It also reports whether each sum is
  an exact tie, which `test_ties` and the sweep's floors use.

The two are DV's code, in `dv/env/`. Neither imports
`doc/examples/fadd_check.py`. The stimulus sets copied from the spec's check
table (C1 to C5, C7) are built from that table's text and the script's set
definitions, and checked against `fadd_check.out`'s printed counts.

- **A third expected value where the spec prints one.** `test_worked_cases`
  and `test_double_rounding` also compare `s` with the literal `s` column of
  the spec's tables, so a fault shared by both oracles can't pass on those
  rows.
- **Oracle self-check, with no RTL** (#87): `dv/env/selfcheck.py`, run with
  plain Python and no simulator, checks:
  - both oracles against the 49 worked cases (`s` with the NaN rule, and the
    NumPy column, raw bits included, so the image's NumPy behaves like the one
    the spec used) and the six D rows (`s` and the float32 column);
  - the reference model against NumPy on every set the tests apply, NaN as a
    class: 0 differences allowed;
  - the stimulus builders against `fadd_check.out`'s counts, e.g. C1: 1703936
    pairs, Inf 253964, NaN 1196020, normal 245760, subnormal 8184, zero 8;
    C5: 786432 ties, 393216 rounding up and 393216 down. This checks that
    the tests apply the sets the spec describes.

  Each cocotb test also reruns the 49-row check before its first vector, a
  few milliseconds, so a broken oracle fails loudly instead of agreeing with
  a broken RTL.

### The NaN comparison

NumPy says only *whether* a result is a NaN. Its NaN bits are the host's
(0xFE00 for Inf − Inf, a propagated payload otherwise; see the NumPy column of
worked cases #42 to #49). So, per [TOP-FP-6] and [FADD-8]:

- if the oracle's result is a NaN (exponent field 31, *m* ≠ 0), the expected
  bits are exactly **0x7E00**, and `s` must equal 0x7E00 bit for bit;
- otherwise `s` must equal the oracle's bits exactly. In particular, +0 and −0
  are told apart, as are +Inf and −Inf.

So a NaN class match isn't enough: 0x7E01, 0xFE00 or 0x7FFF (ANEMOS's Inf −
Inf) fails, and so does a NaN where the oracle has a number, or a number where
it has a NaN. DV's reference model gives 0x7E00 itself, so it needs no such
rule. A failure prints `a`, `b`, `s`, both expected values and NumPy's raw
bits, the lane (wide target), the seed and the opendv `rerun:` line.

## Directed tests

Each directed test is deterministic in *what* it applies. The seed shuffles
the order of the vectors and, on the wide target, which lane each pair lands
in, so every seed gives a different sequence (for [FADD-3]) and a failure
still replays from its seed. Pair counts are ordered pairs, one vector each.
Every test checks every vector against both oracles; the Checks column lists
what it adds.

| Test | Target | Stimulus | Pairs | Checks, beyond the oracles | IDs |
|---|---|---|---|---|---|
| `test_ports` | `fp16_add` | Signal handles `a`, `b` and `s` exist and are 16 bits wide. No toplevel handle is named `clk`, `clock`, `rst`, `rst_n`, `reset`, `en`, `enable`, `subtract`, `op`, `mode`, `rm`, `round_mode`, `flags`, `invalid`, `overflow`, `underflow` or `inexact`. `sub` is left out because the spec's informative structure names an internal signal *sub* ([One way to compute it](../doc/README.md#one-way-to-compute-it), step 1), so a handle `sub` may be internal and failing on it could fail a design that meets [FADD-1]; a `sub` port is caught by the lint check (#100). None of the other names is one of that structure's internal names. cocotb also sees internal signals and can't tell a port's direction, so the [lint check](#harness) is the real check of the port list. One vector (#1) | 1 | as stated | FADD-1, FADD-9 |
| `test_worked_cases` | `fp16_add` | The spec's 49 worked cases, each in the given order and swapped | 98 | `s` = the spec's `s` column; each row's two orders give the same `s`; #48 and #49 give the same `s` | FADD-5 to FADD-8, FADD-10 |
| `test_class_matrix` | `fp16_add` | 13 operands, each with both signs (26): zero 0x0000; subnormals 0x0001 (smallest), 0x0155, 0x03FF (largest); normals 0x0400 (smallest), 0x3C00, 0x3E00, 0x7BFF (largest); Inf 0x7C00; NaNs 0x7C01, 0x7DFF (sNaN), 0x7E00, 0x7FFF (qNaN). Every ordered pair, so every class pair in both orders and with all four sign combinations, x + (−x) and Inf − Inf among them | 676 | the [FADD-5] table and the [FADD-6] sign rule, coded directly (so the class and sign checks don't rest on either oracle): a zero operand gives the other bit for bit, finite + Inf the Inf, Inf − Inf and any NaN 0x7E00, a finite non-zero sum the sign of the larger magnitude, x + (−x) +0 | FADD-4, FADD-5, FADD-6, FADD-8 |
| `test_zero_sums` | `fp16_add` | Every pair whose exact sum is zero: x + (−x) for every finite non-zero x of either sign (63486), and the four pairs of ±0 (4). This is every zero result in the 2³² pairs (the spec's count, 63490) | 63490 | 63489 results are +0 (0x0000) and exactly one, (0x8000, 0x8000), is −0 (0x8000); the builder's count = 63490. The set holds each pair's swap, so [FADD-10] is checked on it | FADD-6, FADD-5, FADD-10 |
| `test_no_state` | `fp16_add` | The 49 worked-case pairs, each applied right after each of 16 predecessor pairs (a NaN operand, Inf − Inf, ±Inf, (−0) + (−0), +0 + −0, 65504 + 65504, the tie #5, the cancellation #14, the widest alignment #20, the smallest subnormal sum #22, …, and the pair itself) | 49 × 16 = 784 sequences, 1568 vectors | the same `s` whatever came before; the first vector of every test, at power-up, is checked like any other | FADD-3, FADD-11 |
| `test_specials` | `fp16_add_wide` | C1: each of the spec's 13 special operands (±0, ±Inf, NaNs 0x7C01, 0x7D55, 0x7DFF, 0x7E00, 0x7FFF, 0xFC01, 0xFDFF, 0xFE00, 0xFFFF) against all 65536 patterns, in both orders | 1703936 | the [FADD-5] table coded directly on every pair: with a zero operand, `s` is the other operand bit for bit (a subnormal or ±65504 included), or [FADD-6]'s zero, or 0x7E00; with an Inf operand, `s` is that Inf, or 0x7E00 for the other Inf or a NaN; result classes = `fadd_check.out` C1; each pair's swap gives the same `s` | FADD-4, FADD-5, FADD-8, FADD-10 |
| `test_nan_classes` | `fp16_add_wide` | Every NaN pattern (2046: quiet and signalling, both signs, every payload) against 16 non-NaN operands (±0, ±0x0001, ±0x0155, ±0x03FF, ±0x0400, ±0x3C00, ±0x7BFF, ±Inf) in both orders (65472); every NaN against every NaN (4186116); and the two Inf − Inf pairs | 4251590 | every result 0x7E00, by the NaN rule; each pair's swap gives the same `s` | FADD-4, FADD-8, FADD-10, VER-4 |
| `test_exponent_grid` | `fp16_add_wide` | C2: every pair of exponent fields 0 … 30, each with 12 values of *m* (0, 1, 2, 0x0AA, 0x155, 0x1FF, 0x200, 0x2AA, 0x300, 0x3FD, 0x3FE, 0x3FF), with equal and opposite signs. This crosses every alignment distance 0 … 29 with additions and subtractions | 276768 | result classes = C2 | FADD-7, FADD-6 |
| `test_subnormals` | `fp16_add_wide` | C3: every subnormal, both signs, with *m* in {0, 0x155, 0x3FF} at every exponent field 0 … 30 (190278); and every ordered pair of non-zero subnormals, both signs (2046² = 4186116) | 4376394 | result classes = C3. On the subnormal pairs, a check that uses neither oracle: every such sum is exact ([FADD-7]), so bits 14 to 0 of `s` equal \|*m*a ± *m*b\| and bit 15 its sign, or `s` = +0 when it is zero (results: 3136518 subnormal, 1047552 normal, 2046 +0); each pair's swap gives the same `s` | FADD-4, FADD-7, FADD-6, FADD-10 |
| `test_ties` | `fp16_add_wide` | Every exact tie of these families: C5 (786432 same-sign ties of `a` in [1, 2) and `b` in [2⁻¹¹, 1), 393216 rounding up and 393216 down, the counts asserted); C5 with both operands negated (786432); the same family with `b` negative (786431 ties, 392959 rounding away from zero and 393472 toward it, from DV's own count); and the ties of the lowest binade that has them, every `a` with *e* = 2, both signs, plus or minus 0x0001 (4094; the two pairs ±2⁻¹³ ∓ 2⁻²⁴ are exact, not ties) | 2363389 | the reference model reports each pair as an exact tie (so the set really is ties), and, separately from both oracles, the result's *m* is even | FADD-7, FADD-6 |
| `test_bounds` | `fp16_add_wide` | C4: every positive finite `a`, with the 4 patterns of `b` nearest 65520 − `a` (the overflow bound) and the 5 negative patterns nearest −`a` (cancellation, x + (−x) included) (206328); and the same pairs with both operands negated (206328) | 412656 | result classes = C4 (Inf 25086, normal 106490, subnormal 43008, zero 31744) on the positive half, and the same classes with the signs mirrored on the negated half, except that its 31744 zeros are still +0 ([FADD-6]) | FADD-7, FADD-6 |
| `test_double_rounding` | `fp16_add_wide` | The spec's D1 to D6, in both orders (12); and C7: `a` with exponent 2⁻¹ … 2¹⁵ and *m* in {0, 1, 0x200, 0x3FF}, against every `b` 13 to 15 binades below, both signs of `b` (417792), the pairs near the bounds of the spec's double-rounding proof | 417804 | D1 to D6: `s` = the table's `s` column, and on D1, where they differ, `s` ≠ the "through 12 bits" column; C7: result classes = C7 (normal 417792), and exactly the spec's 149248 pairs with an inexact float32 sum, so NumPy really rounds twice on them | FADD-7 |

C6 of the spec's check (300000 pairs drawn by a fixed seed) isn't copied: the
sweeps below draw new pairs for every seed.

**The directed cases asked for, and where they are** (VER-4 and #77):

| Case | Test(s) |
|---|---|
| the worked cases | `test_worked_cases` (all 49, both orders) |
| the class matrix | `test_class_matrix` |
| signed zeros: only (−0) + (−0) is −0 | `test_zero_sums` (all 63490 zero results), `test_class_matrix`, `test_worked_cases` #30 to #33 |
| exact zero sums, x + (−x) = +0 | `test_zero_sums`, `test_bounds` (cancellation, both halves), worked cases #27 to #29 |
| Inf + (−Inf) | `test_worked_cases` #42, #43; `test_class_matrix`; `test_specials`; `test_nan_classes` |
| a zero operand returns the other bit for bit | `test_specials` (±0 against all 65536 patterns, both orders, checked by identity), `test_class_matrix`, worked cases #34 to #36 |
| exact subnormal sums | `test_subnormals` (every pair of subnormals), worked cases #22 to #26 |
| RNE ties | `test_ties`, worked cases #4, #5, #8 to #11, #15 |
| overflow bounds | `test_bounds`, worked cases #15 to #20 |
| the double-rounding rows D1 to D6 | `test_double_rounding` |
| every NaN class | `test_nan_classes`, `test_specials` |
| [FADD-10] swapped operands | `test_swapped`, and the swap checks inside the five tests above |
| smallest and largest subnormals and normals (VER-4) | `test_class_matrix`, `test_specials`, `test_subnormals` |

**The worked cases by what they show** (all 49 are in `test_worked_cases`):

| Rows | What |
|---|---|
| #1 to #3 | exact sums; #2 a carry out of the significands raises the exponent; #3 one *q* above 1 |
| #4 to #8 | rounding at 1: a tie down to even (#4), a tie up to even (#5), just above a tie, decided by the sticky bit (#6), just below a tie (#7), a tie whose rounding carry raises the exponent (#8) |
| #9 to #12 | rounding at 2048, *q* = 2: ties down (#9) and up (#10); below a power of two the spacing halves, a tie up (#11) and a result one binade down (#12) |
| #13, #14 | effective subtraction: the sign of the larger operand (#13), a cancellation that normalises left by 11 places (#14) |
| #15 to #21 | the top of the range: the tie at exactly 65520 to +Inf (#15), the largest sum below it to 65504 (#16, #17), the largest sum to +Inf (#18), −Inf (#19), the widest alignment, *d* = 29, only the sticky bit left (#20), a tiny addend far below *q*/2 (#21) |
| #22 to #26 | the subnormal range, every sum exact: the smallest subnormal from a normal minus a subnormal (#22), two subnormals to the smallest normal (#23, #25), subnormal + subnormal (#24), −2⁻²⁴ (#26) |
| #27 to #33 | zero sums: x + (−x) = +0 (#27 to #29), the four pairs of zeros, only #33, (−0) + (−0), gives −0 |
| #34 to #36 | a zero operand gives the other bit for bit, either order, no flush to zero |
| #37 to #41 | infinities: Inf + finite (#37, #38), Inf + −0 (#39), Inf + the same Inf (#40, #41) |
| #42, #43 | invalid: +Inf + −Inf in both orders, to 0x7E00 (NumPy gives 0xFE00, ANEMOS 0x7FFF) |
| #44 to #49 | NaN operands: sNaN not quietened into 0x7E01 (#44), −qNaN gives sign 0 (#45), a NaN second with its payload dropped (#46), a NaN beats an Inf (#47), two NaNs (#48) and the same pair swapped (#49) |

## Sweeps

| Test | Target | Per seed | Per default regression (20 seeds) | Time per seed, measured on the RTL in #78 |
|---|---|---|---|---|
| `test_sweep` | `fp16_add` | 2¹⁸ = 262144 weighted random pairs | 5.2M | 82 to 89 s, mean 86 s |
| `test_swapped` | `fp16_add` | 2¹⁷ = 131072 weighted random pairs, each applied as (`a`, `b`) and then (`b`, `a`): 262144 vectors | 2.6M pairs | 61 to 66 s |

Both targets default to 20 seeds per test (`seeds: 20` in their
`opendv.yaml`, #78) and a 10-minute run limit. The default regression of
both targets, the structured sets included (13.8M pairs per seed on the
wide target), is 280 runs: measured in #78, 2044 s on 4 workers
([`doc/regression.md`](doc/regression.md)). The sizes above were kept in
#78, with the reasons on that page.

**`test_sweep`, weighted random.** Each operand is drawn by class, with the
`fp16_mul` sweep's weights:

| Draw | Weight |
|---|---|
| any of the 65536 patterns, uniform | 20% |
| normal: random sign, *e* in 1 … 30, *m* uniform | 40% |
| subnormal: random sign, *m* in 1 … 1023 | 15% |
| *e* in 0 … 30 with *m* from C2's 12 edge values, random sign | 10% |
| ±0, ±Inf, NaN (random sign and payload) | 5% each |

Then 25% of the pairs are replaced by a pair constructed for the adder, a
quarter of them each:

| Construction | What it reaches |
|---|---|
| a random finite `a`, and `b` one of the 5 patterns nearest −`a` (C4's cancellation, around a random `a`) | exact zero sums, deep cancellation, subnormal results |
| a random finite `a`, and `b` one of the 4 patterns nearest 65520 − `a`, both given one random sign (C4's overflow bound) | ±Inf and ±65504 at the bound |
| a tie from `test_ties`' families (C5, same or opposite signs), both operands moved by one random number of binades where both stay normal, and given one random sign | ties at every exponent, not only at 1 |
| a random finite `a`, and `b` with a random *m*, 11 to 15 binades below `a`, random signs (C7's construction, around a random `a`) | the sticky bit, the widest alignments, inexact float32 sums |

The uniform 20% keeps every pattern possible, so the weighting can't exclude
anything.

The test also checks its own stimulus before its first vector, from the
reference model's results. It fails if fewer than 1% of its results fall in
any of the five classes (zero, subnormal, normal, Inf, NaN), in either sign
of subnormal, normal and Inf, or in +0; if fewer than 0.02% are −0 (one pair
in 2³²; the 5% zero draw makes it about 0.05%); if fewer than 0.5% of its
pairs are exact ties; or if fewer than 5% have an inexact float32 sum. So the
weighting can't drift until a class goes unseen.

**Coverage bins.** The sweep counts its pairs in cocotb-coverage bins
(`dv/env/fadd_coverage.py`, written to `coverage.yml`, named in
`opendv.yaml`'s `coverage.functional`): the result's class and sign; ties
rounded up and down; effective addition or subtraction (the operands' signs
equal or not); the alignment distance *d* between the operands' exponents
(0, 1, 2 … 13, 14 and more, the spec's informative terms); and inexact
float32 sums. `regress` adds them over the seeds, so a regression reports how
many of each it checked. A total across runs lives only there.

**`test_swapped`** ([FADD-10]): the same draws. Each pair is applied in both
orders, and the two `s` are compared with each other, bit for bit, with no
oracle. This is the "one swapped sweep" of the spec's choice table. A NaN
must match too (both 0x7E00), and so must a zero's sign. The two results are
also checked against both oracles.

**Sweep size by plusarg.** `test_sweep` and `test_swapped` read the number of
pairs from `+N=<pairs>`, defaulting to the sizes above. A longer sweep is a
`dv.tests` entry in `src/fp16_add/opendv.yaml` with its own `plusargs`,
`seeds` and `timeout` (and `skip: true` if it shouldn't run in every
regression), never a change to the test code. None is planned: see below.

**Why these sizes.**

- Covering all 2³² pairs on the RTL is not a goal (the maintainer's decision
  in #86, which applies here). The spec has already run its two models,
  NumPy, a float32 path and ANEMOS on all 2³² pairs ([how the cases are
  checked](../doc/README.md#how-the-cases-are-checked)). What the RTL has to
  meet is covered by the structured sets, which reach each bound and class
  deliberately, and by the random sweeps.
- The structured sets (`test_specials` to `test_double_rounding`, 13.8M pairs
  per seed) run in every regression. They hold every zero result there is,
  every pair of subnormals, every NaN against every NaN, every exponent pair
  in both sign cases, every overflow and cancellation bound for each `a`,
  2.36M ties, and the pairs the double-rounding proof is tightest on. The
  wide target makes them cost about a minute per seed instead of about 22
  minutes on one lane.
- On a deterministic set, a second seed changes only the vector order and the
  lanes. That is cheap on the wide target, so these tests take the target's
  20 seeds rather than a `seeds:` entry of their own.
- The single-lane sweeps are kept small (2¹⁸ per seed, about 1.5 min each). Their
  job is random class mixes and random vector orders on the real toplevel,
  not volume.
- More seeds (`--seeds N`) scale every sweep linearly, with no change to the
  tests.

## Seeds and reproducibility

- Every test reads its randomness from cocotb's `random`, which opendv seeds,
  or from `OPENDV_SEED`. No test picks its own seed. Seeds start at 1: opendv
  refuses seed 0. Every failure prints the seed and the `rerun:` line.
- The root `opendv.yaml`'s power-up settings ([TOP-ARCH-9], [VER-15]) apply to
  both targets. `fp16_add` has no state, so the power-up values should change
  nothing. A first-vector failure that comes and goes with the seed points at
  hidden state ([FADD-3]).
- One cocotb test function per test module, named like the module
  (`tests/test_ties.py` holds `test_ties`). That way `opendv targets`, `run`
  and `regress` all show the same names.
- Per-test settings (seeds, plusargs, timeout, waves, skip) go in `dv.tests`
  entries of the target's `opendv.yaml`, never into the test code. Both
  targets' `opendv.yaml` set `seeds: 20` and `timeout: 10m` (#78), so a hung
  run stops long before the default hour.
- Throwaway projects (a stub for a review page, a cut-down test) go in
  `src/fp16_add/dv/sim/scratch/`, git-ignored, and are deleted after.

## Review pages

In [`doc/`](doc/README.md): `worked_cases.md`, `zero_sums.md`, `ties.md`,
`double_rounding.md`, `wide_harness.md`, `sweeps.md` and `ports_lint.md`
(#87); `directed_sets.md` (`test_class_matrix`, `test_no_state`) and
`regression.md`, the sign-off regression and the exhaustive self-check
(#78).

Pages go in `dv/doc/`, with GTKWave images and markers (the waves skill). Each
page shows a run where the check fails on purpose.

| Page | Shows | Deliberate failure |
|---|---|---|
| worked cases and the NaN rule | a few worked cases (#5, #15, #27, #33, #42, #44) on `a`, `b` and `s`, with markers on each vector and its check | one expected bit flipped in a copy of the table; the NaN rule loosened to a class match, then a stub that gives 0x7FFF for #42 (ANEMOS's NaN) is caught by the real rule |
| zero sums | the −0 pair among the 63490, and a few x + (−x) | a stub that gives −0 for a negative x + (−x) (the IEEE round-toward-−∞ sign) |
| ties and the reference model | a toy trace of one C5 tie through the integer model: the exact sum in units of 2⁻²⁴, the half-*q* test, the even *m* | the reference model switched to ties away from zero is caught by the self-check against NumPy and by the even-*m* check |
| double rounding | D1 to D6 on the waveform | a reference that rounds through a 12-bit intermediate fails D1, as the spec's table predicts |
| the wide harness | reuses `fp16_mul`'s page if the harness moves to `src/common/dv/` unchanged; otherwise a toy trace of 4 pairs and their lanes | a stub wrapper with two lanes swapped |
| sweeps | the weighted draws, the stimulus floors, the coverage totals | uniform draws with no constructed pairs trip the floors |
| ports and lint | `opendv lint fp16_add_wide` on the RTL, and on throwaway stubs with an extra `sub` input, a 15-bit `s` and an inverted direction | the three stubs |
| directed sets | the first vectors of `test_class_matrix` (and its Inf − Inf) and `test_no_state`, the power-up vector marked | a wrong expected table (Inf − Inf as an Inf); a stub with a latch, each caught by the test's check that uses neither oracle |
| regression | the 20-seed regression of both targets, the sweep's coverage totals, the rates on the RTL, the exhaustive self-check | none: the pages above show each check failing |

## Not covered, or not yet verified

- [FADD-3]'s X/Z clause, [FADD-1]'s "no parameters" and [FADD-11]'s delay are
  uncovered here, as the table above says. [FADD-2] belongs to the parent.
- The tests pass the 20-seed regression on the merged RTL (#78). They are
  as written in #87; the seeds and the sweep sizes are the only knobs, and
  `--seeds N` or `+N=<pairs>` scales them without a change to the tests.
- `test_specials`' identity check, `test_subnormals`' exact-sum check and
  `test_swapped`'s own comparison have not been shown failing on a stub of
  their own; the zero-sums page shows a stub that breaks a swap check.
- The counts of DV's own sets (the negated and opposite-sign ties, the
  lowest-binade ties, the zero sums, the subnormal pairs) come from a
  throwaway script of mine: an integer model of [FADD-7], which agreed with
  NumPy 2.5.1 on every one of those pairs. #87's builders and self-check
  recompute them.
- An RTL-against-ANEMOS check isn't run at unit level. The spec ran ANEMOS's
  `half` on all 2³² pairs and found it equal to bankside's model on every
  non-NaN result, signs of zero included ([ANEMOS
  compared](../doc/README.md#anemos-compared)), so a pass against the oracles
  implies agreement with ANEMOS outside NaN bits. [VER-2] compares them at
  kernel level.

- `env/`: the verification environment: both oracles and the self-check, the
  stimulus builders, the coverage bins.
- `tests/`: the cocotb tests on the `fp16_add` target.
- `wide/`: the `fp16_add_wide` target (the wrapper, its filelist and tests).
- `doc/`: review pages.
