# The reference model's functional core and its unit tests

Owner: DV. Task #114. Plan: [unit_testplan.md](../unit_testplan.md#the-reference-models-interface).

This page shows that the model's functional core does what the spec says,
checked against plain NumPy, and that the tests that check it can fail.
These are plain pytest tests of Python code with no RTL under test, so the
page has no waveforms. The proof is in three parts: the worked toy examples
(section 1), the test results (section 2), and the faults the tests catch
(section 3).

Everything here was produced at commit `a5699ee`, with these commands run
from the repo root. Sections 1 and 3 were regenerated at `7b5acbe` (#115),
when `Model()` became the cycle level and the fault script began to run
every model test: toy 1's S5 write is now in cycle 10, four cycles after
its slot, and section 3's table now lists the #115 tests that also catch
each fault. Section 2 is #114's run; the cycle level's results are on
[model_cycle.md](model_cycle.md).

```
.venv/bin/python src/top/dv/doc/model_toy.py           # section 1
.venv/bin/python -m pytest src/top/dv/unit --seed 1    # section 2 (the CI command)
.venv/bin/python src/top/dv/doc/model_faults.py        # section 3
```

## What the code does

All of it is in `src/top/dv/env/` and written from the spec. The
fetch also follows `pcu_ctrl`'s doc ([CTRL-6] to [CTRL-9]), which puts the
top rules for the slot in one place. Decode goes through `isa.py`, which
reads the yaml.

| File | What it holds |
|---|---|
| `fp16_lane.py` | the lane operations: `add` and `mul` as NumPy float16 with NaN as 0x7E00 ([TOP-FP-2], [TOP-FP-6]); `relu` by the sign bit ([TOP-FP-8]); `lanes`/`pack` (lane *l* is bits 16*l* + 15 to 16*l*, [TOP-ISA-29]); `broadcast` ([TOP-ISA-11]) |
| `model_core.py` | the state (`RegFiles`: `None` means the written flag is clear; `Control`: PC, loop state, NOP counter, `err_illegal`, and `loop_set_pc` for #115's run-time [TOP-ISA-6] check). `plan_slot` is S1: the fetch, the JUMP resolution, and the slot kinds NOPSLOT, ILLJ, HOLD, ILL, NOP, EXIT and OP, with the next control state kept apart until the edge. `decode_op` gives what a legal data or ALU word reads and writes. The datapath is one function per stage: `read_sources` (S2), `mult_stage` (S3), `add_stage` (S4, MAC's accumulator read there), `result_write` (S5) |
| `model.py` | `Model`, `CycleIn`, `CycleOut`, `Report` as the plan fixes them. `Model(inorder=True)`, #114's stand-in, runs a slot's whole datapath in the cycle after its trigger. From #115 `Model()` is the cycle level ([model_cycle.md](model_cycle.md)) |
| `bank.py` | the v1 bank: the read is sampled at the end of the cycle and the data comes the next cycle; the write goes first on the same edge; a write before the first reset ends is ignored |
| `harness.py` | `reset`, `load` (a configuration write while idle), `program`, `run`, `drain`, `read` (a debug read) |

**Kept for #115.** The cycle level puts each stage function in its pipeline
stage under the same `step`. The stand-in already follows the cycle rules
that don't depend on the pipeline: the slot rule ([TOP-IF-1]), `bank_rd` in
the slot's own cycle ([TOP-IF-2]), `err_illegal` from the next cycle on
([TOP-ISA-24]), `busy` ([TOP-IF-7]), the configuration gate ([TOP-IF-8],
[TOP-IF-10]), and the write-through debug read ([TOP-IF-11], [TOP-IF-12]).
Two things are not cycle-exact: when a write lands (one cycle after the
trigger here, four in S5), and a reset while slots are in flight. Neither
appears in #114's tests, which keep every programming rule and look only at
results. The [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7] and
[TOP-IF-6] reports are #115's. Their inputs are already there: `loop_set_pc`
for [TOP-ISA-6], the HOLD slot for [TOP-ISA-7], and the issue history,
cleared at reset, for the hazards (#125).

**The tests** (`src/top/dv/unit/test_model_*.py`) build each expected value
in the test itself. The lane routing is written from the spec's table for
the instruction, and the arithmetic comes from `np_oracle.py`. The oracle
imports only NumPy, which `test_oracle_independent` checks, and does one
float16 operation per `+` and `*`, with NaN as 0x7E00 and ReLU as
`np.where(np.signbit(x), 0, x)`. Every stimulus program is assembled with
all rule checks on. Every bench fails on any report it doesn't expect. The
guide's worked programs and tables (GEMV, the ReLU loop, `JUMP -1, 2`,
cases 6 to 9, the [TOP-ISA-2] program) are read from its text at run time
(`spec_cases.py`, `model_spec_cases.py`).

## 1. Worked examples (toy)

Toy 1 traces the plan's MAD witness through the test's code. The stimulus
is the configuration writes and two triggers through the harness. The model
is its stage functions. The expected value comes from the oracle's two
float16 operations. The check compares all 16 lanes. Toy 2 shows how
`test_control_jump_broken` compares the model's slot trace with the guide's
table for case 9. The test reads that table from the guide's text.

### Toy 1: test_unfused_witness, the MAD

Program (assembled with every rule check on):

```
0xA00B0011  MAD GRF_A[0], GRF_A[1], GRF_B[1], SRF_A[1]
0x20000000  EXIT
```

Every cycle the harness drove (`h.outs`), from the reset on:

| Cycle | Inputs | Slot issued | Write at the end of the cycle | busy | err_illegal | dbg_rd_data lane 0 |
|---|---|---|---|---|---|---|
| 0 | rst_n = 0 | – | – | – | – | – |
| 1 | cfg CRF[0] | – | CRF[0] ← 0xA00B0011 (cfg) | 0 | 0 | – |
| 2 | cfg CRF[1] | – | CRF[1] ← 0x20000000 (cfg) | 0 | 0 | – |
| 3 | cfg GRF_A[1] | – | GRF_A[1] ← 0x3C02 (cfg) | 0 | 0 | – |
| 4 | cfg GRF_B[1] | – | GRF_B[1] ← 0x3C02 (cfg) | 0 | 0 | – |
| 5 | cfg SRF_A[1] | – | SRF_A[1] ← 0xBC00 (cfg) | 0 | 0 | – |
| 6 | trigger | PC 0 OP | – | 0 | 0 | – |
| 7 | trigger | PC 1 EXIT | – | 1 | 0 | – |
| 8 | idle | – | – | 1 | 0 | – |
| 9 | idle | – | – | 1 | 0 | – |
| 10 | idle | – | GRF_A[0] ← 0x1C00 (S5) | 1 | 0 | – |
| 11 | idle | – | – | 1 | 0 | – |
| 12 | idle | – | – | 0 | 0 | – |
| 13 | debug read GRF_A[0] | – | – | 0 | 0 | 0x1C00 |

Lane 0, the model's stages (`model_core`) and the oracle's steps (`np_oracle.mad`):

| Step | Model | Oracle (NumPy float16) |
|---|---|---|
| S2: sources | 0x3C02, 0x3C02, SRF_A[1] = 0xBC00 (broadcast) | a = b = 0x3C02 (1 + 2^-9), c = 0xBC00 (-1) |
| S3: round(a × b) | 0x3C04 | `a * b` = 0x3C04 (1 + 2^-8; exact 1 + 2^-8 + 2^-18) |
| S4: round(product + c) | 0x1C00 | `p + c` = 0x1C00 (2^-8) |
| fused, for contrast | – | 0x1C01 |

The check: `unpack(read GRF_A[0]) == npo.mad(a, b, c)` on all 16 lanes: pass (lane 0 0x1C00). Reports: none.

### Toy 2: test_control_jump_broken, case 9

The model's columns are `CycleOut.slot` (the kind, the PC, the JUMP resolved, and the loop state after the slot) and the `err_illegal` output in the next cycle.

```
MOV GRF_A[0], EVEN_BANK
JUMP -1, 1
JUMP -2, 0                 ; follows a JUMP; IMM1 = 0, never taken
EXIT
```

| Slot | Guide: issued | Model: kind, PC | JUMP resolved | Guide: err after | Model | Guide: loop after | Model |
|---|---|---|---|---|---|---|---|
| 1 | OP 0 | OP 0 | – | 0 | 0 | active 0 | active 0 |
| 2 | OP 0 | OP 0 | PC 1 | 0 | 0 | active 1, cnt 0 | active 1, cnt 0 |
| 3 | HOLD 2 | HOLD 2 | PC 1 | 0 | 0 | active 0 | active 0 |
| 4 | EXIT 3 | EXIT 3 | PC 2 | 0 | 0 | active 0 | active 0 |
| 5 | OP 0 | OP 0 | – | 0 | 0 | active 0 | active 0 |

## 2. Results: PASS

`.venv/bin/python -m pytest src/top/dv/unit --seed 1`: **102 passed** in
about 25 s locally (Python 3.12.3, pytest 9.2.0, NumPy 2.5.1). 44 of those
are the model's; the other 58 are the assembler's. The model's tests alone
take about 15 s. The suite also passes with `--seed 7`, `99`, `2024` and
`31337`. The CI run and its time are in the PR.

The 44 runs come from 24 test functions. `test_relu_exhaustive` (6 paths),
`test_copy_bits_exhaustive` (10 paths), `test_control_nop` (*n* = 0, 1, 2,
255) and `test_control_jump_broken` (cases 6 to 9) are parametrized.

| Test | What it checks | IDs | Result |
|---|---|---|---|
| `test_mov_pairs` | the 20 legal MOV pairs, R = 0, three times each: vector copy, SRF broadcast, GRF → SRF lane 0, scalar copy, load, store | [TOP-ISA-15], [TOP-ISA-11], [TOP-ISA-29], [TOP-FP-9] | pass |
| `test_mov_relu_pairs` | the same 20 with R = 1; GRF → SRF with lane 0 negative and the others positive, and the reverse | [TOP-ISA-30], [TOP-FP-8] | pass |
| `test_fill_pairs` | the 4 FILL pairs, with R = 0 and with R = 1 (the word built with `encode`) | [TOP-ISA-16] | pass |
| `test_relu_exhaustive` (6) | all 65536 patterns through MOV(RELU): GRF → GRF, load and store through `step`; GRF → SRF, SRF → GRF and SRF → SRF through `model_core.execute`, plus 2048 through `step` | [TOP-FP-8], [TOP-ISA-30] | pass |
| `test_copy_bits_exhaustive` (10) | all 65536 patterns, the 2046 NaNs among them, unchanged: MOV R = 0 on six paths, FILL load and store with R = 0 and 1 | [TOP-FP-9], [TOP-ISA-16] | pass |
| `test_add`, `test_mul` | every legal combination (40, 32), three times each, against `a + b` and `a * b` | [TOP-ISA-17], [TOP-ISA-18], [TOP-FP-2] | pass |
| `test_mad` | every legal combination (32), three times each, against `(a * b) + c`; with a bank src1, SRC1# 0 to 7, each SRF_A entry holding a different value | [TOP-ISA-19], [TOP-ISA-20], [TOP-ISA-22], [TOP-FP-3] | pass |
| `test_mac` | the 16 pairs; six chains of 6 to 24 back-to-back MACs into two interleaved accumulators, against `acc + (a * b)` in program order | [TOP-ISA-21], [TOP-ISA-22], [TOP-FP-3], [TOP-HAZ-4] | pass |
| `test_unfused_witness` | the plan's MAD witness (0x1C00, fused gives 0x1C01) and MAC order witness (0x3C00, sums of products first gives 0x3C01) | [TOP-FP-3] | pass |
| `test_srf_broadcast` | every SRF source of ADD, MUL, MAD (SRF_M and the addend), MAC and MOV into a GRF, against GRF operands with 16 different lanes | [TOP-ISA-11] | pass |
| `test_lane_numbering` | lane *l* holds *l* + 1, packed by bit position in the test; MOV, ADD, MUL, MAD, MAC and a store give the lane-*l* result in bits 16*l* + 15 to 16*l* | [TOP-ISA-29], [TOP-ARCH-2] | pass |
| `test_fp_classes` | ADD, MUL, MAD, MAC over all 400 pairs of a 20-value class grid; 17 directed cases with the spec's bits: ties to even, overflow, subnormal results, x + (−x) = +0, (−0) + (−0) = −0, the product's sign, 0 × Inf, Inf − Inf | [TOP-FP-1], [TOP-FP-2], [TOP-FP-4], [TOP-FP-5] | pass |
| `test_nan_canonical` | all 2046 NaN patterns as either operand of ADD and MUL, the product operands and the addend of MAD, MAC's product and accumulator; 0 × ±Inf, Inf − Inf: exactly 0x7E00 | [TOP-FP-6] | pass |
| `test_guide_kernels` | the guide's GEMV (4 random runs) and in-place ReLU loop (*n* = 1, 2, 5, 33; columns with −0 and negative NaNs), read from its text, against sequential float16 sums and sign-bit ReLU | [TOP-FP-3], [TOP-FP-8], [TOP-ISA-3] | pass |
| `test_oracle_independent` | `np_oracle.py` imports only NumPy | – | pass |
| `test_ignored_fields` | 150 random legal instructions, with NOP and EXIT around them, with random ignored fields and unused bits: the same registers, bank and slots as the clean words, `err_illegal` 0 | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16], [TOP-ISA-25] | pass |
| `test_illegal_classes` | 59 illegal words, every class of VER-8: one slot, no write (every entry and column checked), no bank read, PC + 1, `err_illegal` 0 in the slot and 1 after, sticky through EXIT and a new run. Then inside a loop body (the body still runs IMM1 + 1 times), an out-of-range JUMP held over from another JUMP (HOLD, then ILLJ), and the guide's [TOP-ISA-2] program | [TOP-ISA-2], [TOP-ISA-23], [TOP-ISA-24], [TOP-ISA-26], [TOP-ISA-27] | pass |
| `test_control_nop` (4) | `NOP n` for *n* = 0, 1, 2, 255: max(*n*, 1) slots; the next instruction's result appears only after the trigger that follows | [TOP-ISA-12], [TOP-PIPE-3] | pass |
| `test_control_jump_table` | each row of the loop-state table; IMM1 = 0 and a later JUMP's own loop; IMM1 = 1, 7, 2047 with IMM0 = 1 and IMM0 = PC (counted by a MAC: the body runs IMM1 + 1 times); no JUMP slot; the guide's `JUMP -1, 2` table, row by row | [TOP-ISA-3], [TOP-ISA-4], [TOP-ISA-13], [TOP-ISA-14], [TOP-ARCH-10] | pass |
| `test_control_jump_broken` (4) | the guide's cases 6 to 9, slot by slot against the bankside columns of its tables (issued, `err_illegal` after, loop state after); case 8 for 14 slots, then reset | [TOP-ISA-26], [TOP-ISA-27], [TOP-ISA-28], [TOP-ISA-6], [TOP-ISA-7] | pass |
| `test_control_exit` | EXIT, then three new runs from CRF[0]; a loop and an IMM1 = 0 JUMP that fall through into EXIT, then a new run | [TOP-ISA-5] | pass |
| `test_pc_wrap` | 32 words with no EXIT: PC 31 → 0; also a JUMP that falls through at PC 31, `NOP 2` there, and an illegal word there | [TOP-ISA-8] | pass |
| `test_written_flags` | an S2 read, MAD's addend, a MAC accumulator and an executed CRF entry, never written: one `unwritten-read` report each, and `predicting` False from then on. A debug read gives None and no report. Configuration and S5 writes set the flag, and reset clears none. A write ignored while busy, one to an unused select or an index above 7, one with a trigger, and one before the first reset set no flag | [TOP-ARCH-5], [TOP-ARCH-9], [TOP-IF-13] | pass |

## 3. The checks can fail

`model_faults.py` puts one fault at a time into the source of `fp16_lane.py`,
`model_core.py`, `model.py` or `np_oracle.py`. It does this in memory only;
the files on disk aren't touched. Then it runs the model's tests at
`--seed 1`: since #115, every `test_model_*.py`, the cycle level's three
files included, so the table also lists the #115 tests that catch each
fault. Most faults are a plausible misreading of the spec, and several
are what ANEMOS does where bankside differs. The last two break the
expectation (the oracle), not the model. All 26 are caught, and the script
exits 1 if one isn't. The table below was regenerated at `b406333`.

no fault: 81 passed in 109.20s (0:01:49)

| Fault | What it breaks | Tests that fail |
|---|---|---|
| `fused_mad` | MAD fused: one rounding, not two ([TOP-FP-3]) | `test_mad`, `test_srf_broadcast`, `test_unfused_witness` |
| `fused_mac` | MAC fused: one rounding, not two ([TOP-FP-3]) | `test_fp_classes`, `test_guide_kernels`, `test_mac`, `test_srf_broadcast` |
| `nan_kept` | NaN results keep NumPy's bits, not 0x7E00 ([TOP-FP-6]) | `test_add`, `test_fp_classes`, `test_guide_kernels`, `test_mac`, `test_mad`, `test_mul`, `test_nan_canonical`, `test_srf_broadcast` |
| `neg_zero_plus` | an arithmetic -0 written as +0 (ANEMOS's bank writes, [TOP-FP-5]) | `test_add`, `test_fp_classes`, `test_mac`, `test_mad`, `test_mul`, `test_srf_broadcast` |
| `flush_subnormal` | subnormal results flushed to zero ([TOP-FP-4]) | `test_add`, `test_fp_classes`, `test_mac`, `test_mad`, `test_mul`, `test_srf_broadcast` |
| `relu_value` | ReLU by value < 0 (ANEMOS), not the sign bit ([TOP-FP-8]) | `test_guide_kernels`, `test_mov_relu_pairs`, `test_relu_exhaustive` |
| `relu_srf_none` | R ignored for an SRF destination (ANEMOS, [TOP-ISA-30]) | `test_mov_relu_pairs`, `test_relu_exhaustive` |
| `relu_bank_none` | R ignored for a bank destination (ANEMOS, [TOP-ISA-30]) | `test_mov_relu_pairs`, `test_relu_exhaustive` |
| `fill_relu` | FILL applies R ([TOP-ISA-16] says it is ignored) | `test_copy_bits_exhaustive`, `test_fill_pairs`, `test_ignored_fields` |
| `srf_lane1` | GRF -> SRF takes lane 1, not lane 0 ([TOP-ISA-29]) | `test_copy_bits_exhaustive`, `test_mov_pairs`, `test_mov_relu_pairs`, `test_relu_exhaustive` |
| `no_broadcast` | an SRF source on lane 0 only, not broadcast ([TOP-ISA-11]) | `test_add`, `test_control_exit`, `test_control_jump_table`, `test_control_nop`, `test_copy_bits_exhaustive`, `test_fp_classes`, `test_guide_kernels`, `test_illegal_classes`, `test_lane_numbering`, `test_mac`, `test_mad`, `test_mov_pairs`, `test_mov_relu_pairs`, `test_mul`, `test_nan_canonical`, `test_pc_wrap`, `test_relu_exhaustive`, `test_reset_in_flight`, `test_srf_broadcast`, `test_unfused_witness` |
| `lane_order` | lanes read in the wrong order: lane 0 at the top bits ([TOP-ISA-29]) | `test_add`, `test_copy_bits_exhaustive`, `test_dbg_reads`, `test_fill_pairs`, `test_fp_classes`, `test_guide_kernels`, `test_lane_numbering`, `test_mac`, `test_mad`, `test_mov_pairs`, `test_mov_relu_pairs`, `test_mul`, `test_relu_exhaustive`, `test_srf_broadcast` |
| `mad_addend_idx` | MAD's addend indexed by DST#, not SRC1# ([TOP-ISA-20]) | `test_fp_classes`, `test_haz5_broken`, `test_hazard_sweep`, `test_lane_numbering`, `test_mad`, `test_nan_canonical`, `test_random_inorder`, `test_srf_broadcast`, `test_unfused_witness`, `test_written_flags` |
| `mac_acc_entry` | MAC accumulates into GRF_B[0], not GRF_B[DST#] ([TOP-ISA-21]) | `test_control_jump_table`, `test_hazard_cases`, `test_hazard_sweep`, `test_illegal_classes`, `test_lane_numbering`, `test_mac`, `test_nan_canonical`, `test_srf_broadcast` |
| `nop0_256` | NOP 0 lasts 256 slots (ANEMOS), not 1 ([TOP-ISA-12]) | `test_control_nop` |
| `imm1_zero_taken` | a JUMP with IMM1 = 0 taken (ANEMOS), not never taken ([TOP-ISA-13]) | `test_control_exit`, `test_control_jump_broken`, `test_control_jump_table`, `test_err_illegal_timing`, `test_every_slot_entry`, `test_guide_kernels`, `test_illegal_classes`, `test_rule_reports` |
| `loop_once_less` | the body runs IMM1 times, not IMM1 + 1 ([TOP-ISA-3]) | `test_control_exit`, `test_control_jump_table`, `test_exit_loop_cleared`, `test_guide_kernels`, `test_illegal_classes` |
| `hold_skips` | a held-over JUMP skipped, option (b) of [TOP-ISA-27] | `test_illegal_classes` |
| `ill_no_flag` | an illegal word doesn't set err_illegal ([TOP-ISA-24]) | `test_err_illegal_timing`, `test_illegal_classes` |
| `illj_taken` | IMM0 > PC not illegal ([TOP-ISA-26]): the JUMP wraps | `test_control_jump_broken`, `test_illegal_classes`, `test_rule_reports` |
| `pc_no_wrap` | PC + 1 doesn't wrap from 31 to 0 ([TOP-ISA-8]) | `test_pc_wrap` |
| `cfg_while_busy` | a configuration write while busy takes effect ([TOP-IF-8]) | `test_busy_cases`, `test_busy_loop_and_stop`, `test_cfg_ignored`, `test_dbg_reads`, `test_rule_reports`, `test_written_flags` |
| `no_unwritten_report` | a source read of an entry never written isn't reported ([TOP-ARCH-5]) | `test_written_flags` |
| `reset_clears_rf` | reset clears the register files (ANEMOS, [TOP-ARCH-5]) | `test_err_illegal_timing`, `test_hazard_reset_bank_cases`, `test_hazard_reset_cases`, `test_hazard_reset_count`, `test_reset_in_flight`, `test_written_flags` |
| `oracle_maximum` | broken expectation: the oracle's ReLU is np.maximum(x, 0) | `test_guide_kernels`, `test_mov_relu_pairs`, `test_relu_exhaustive` |
| `oracle_fused` | broken expectation: the oracle's MAD is fused | `test_mad`, `test_srf_broadcast`, `test_unfused_witness` |

`exit_keeps_loop` (EXIT sets only PC ← 0 and leaves the loop state, as in
ANEMOS, [TOP-ISA-5]) was kept apart here in #114, because no #114 test
could catch it: without a CRF write in mid-kernel, no program issues EXIT
while `loop_active` = 1 (spec gap #155). It is now in the cycle level's
group, caught by `test_exit_loop_cleared` ([model_cycle.md](model_cycle.md#3-the-checks-can-fail)).

One failure as pytest prints it, with the rerun line the conftest adds
(`.venv/bin/python src/top/dv/doc/model_faults.py fused_mad`, trimmed):

```
_____________________________ test_unfused_witness _____________________________
src/top/dv/unit/test_model_fp.py:202: in test_unfused_witness
    check(unpack(b.read("GRF_A", 0)), want, "MAD witness")
src/top/dv/unit/test_model_fp.py:28: in check
    assert bad.size == 0, (f"{what}: {bad.size} lanes differ, first: input index {int(bad[0])}, "
E   AssertionError: MAD witness: 16 lanes differ, first: input index 0, got 0x1C01, want 0x1C00
E   assert 16 == 0
E    +  where 16 = array([ 0,  1,  2,  3,  4,  5,  6,  7,  8,  9, 10, 11, 12, 13, 14, 15]).size
------------------------------------ rerun -------------------------------------
.venv/bin/python -m pytest src/top/dv/unit/test_model_fp.py::test_unfused_witness --seed 1
```

## Decisions

All are **[bankside]**, DV's own; the PR lists the options weighed.

- **The stand-in runs a slot in the cycle after its trigger.** The plan
  said "in its S1 cycle". A slot with a bank source can't run in S1: its
  data comes the next cycle ([TOP-IF-2]), and the bank is outside the model.
  Running every slot one cycle later keeps the order, and with it the
  in-order results, and needs no bank inside the model.
- **`model.py` and a minimal `bank.py` are in #114.** The plan gives both to
  #115. The harness can't run a program without them, so #114 has the
  stand-in `Model` (`inorder=True`, the default until #115) and the bank's
  behaviour. #115 adds the cycle level and `test_bank_model`.
- **The SRF paths of the exhaustive tests** send all 65536 patterns through
  `model_core.execute`, the function `step` calls for the slot, and a
  seeded 2048 through `step`. Through `step` alone that would be 65536
  instructions per path, about 20 s more in CI. The vector paths go through
  `step` exhaustively.
- **The extra cases go into the plan's test functions**, not new ones: the
  guide's trace in `test_control_jump_table`, the loop body, the held-over
  JUMP and the [TOP-ISA-2] program in `test_illegal_classes`. So the plan's
  coverage table stays as it is.
- **The PC after a JUMP falling through at PC 31 is 0.** `pcu_ctrl`'s
  [CTRL-7] says "`pc` + 1 (modulo 32)" and [CTRL-9] says "+ 1" wraps from 31
  to 0. The top guide doesn't say it for the JUMP, but the spec does, so no
  spec gap was filed. `test_pc_wrap` checks it.
- **An unwritten CRF word, or an unwritten source, is read as 0** after its
  report, so the model can go on. Its results are no longer predicted
  (`predicting` is False), and VER-1 stops at the report.

## Not verified

- **EXIT's loop-state clear ([TOP-ISA-5]) couldn't be observed in #114.**
  The fault `exit_keeps_loop` (EXIT sets only PC ← 0, as in ANEMOS) failed
  no #114 test: without a CRF write in mid-kernel no program issues EXIT
  while `loop_active` = 1 (spec gap #155). #115's `test_exit_loop_cleared`
  (cases G and H of #155) catches it; see [model_cycle.md](model_cycle.md).
- **Not cycle-exact in #114**: the cycle of register-file and bank writes,
  a reset with slots in flight, and the rule-break reports. #115 added the
  cycle level and its tests ([model_cycle.md](model_cycle.md)).
- **The SRF paths** are exhaustive through the datapath function, and
  sampled (2048) through `step`.
- **NumPy as the oracle** relies on its float16 `+` and `*` being correctly
  rounded. The theory of operation says so, and the plan's witnesses and
  the directed cases of `test_fp_classes` agree with the spec's bits. It
  wasn't checked here against another FP16 implementation.
- **The CI run's time** is in the PR, not on this page.

## Requirements

Each test's IDs are in the table in section 2. The system testplan's
[testplan.yaml](../testplan.yaml) maps every top-level ID to its tests
(#120; see the unit testplan's
[Requirement coverage](../unit_testplan.md#requirement-coverage)).
