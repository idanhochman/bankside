# The reference model's cycle level and its unit tests

Owner: DV. Task #115. Plan: [unit_testplan.md](../unit_testplan.md#the-reference-models-interface).

This page shows that the model's cycle level does what the spec says,
cycle by cycle, and that the tests that check it can fail. These are plain
pytest tests of Python code with no RTL under test, so the page has no
waveforms: its worked examples are the model's own per-cycle outputs, set
against the spec's tables. The proof is in three parts: the worked
examples (section 1), the test results (section 2), and the faults the
tests catch (section 3).

Everything here was produced at commit `b406333`, with these commands run
from the repo root:

```
.venv/bin/python src/top/dv/doc/model_cycle_toy.py            # section 1
.venv/bin/python src/top/dv/doc/model_cycle_toy.py G-fault    # section 3, the toy
.venv/bin/python -m pytest src/top/dv/unit --seed 1           # section 2 (the CI command)
.venv/bin/python src/top/dv/doc/model_faults.py               # section 3
```

## What the code does

`Model()` (`src/top/dv/env/model.py`) is now the cycle level; #114's
stand-in stays as `Model(inorder=True)`. The interface is unchanged
(`step(CycleIn) -> CycleOut`, the bank outside the model), with two new
trace fields.

- **S1**, in the trigger's cycle ([TOP-IF-1]): `model_core.plan_slot` (the
  fetch, the JUMP, the slot's kind), the bank request ([TOP-IF-2]) and the
  run-time rule checks. Every slot, whatever it issues, becomes an entry
  ([TOP-PIPE-4]).
- **S2 to S5**, one stage per cycle: `read_sources` in S2, `mult_stage` in
  S3, `add_stage` in S4 (MAC's accumulator), the write in S5 ([TOP-PIPE-1]).
  Each cycle evaluates S5 first; its write is what every read port of that
  cycle sees (`_WriteThrough`: [TOP-HAZ-1], the bypass of [TOP-HAZ-2], the
  debug port of [TOP-IF-12]). So a read in cycle *t* sees exactly the writes
  whose S5 cycle is *t* or earlier, which is [TOP-HAZ-5] when [TOP-HAZ-3]
  is broken; the v1 bank (`bank.py`, write first) gives [TOP-HAZ-7].
- **Reset** ([TOP-IF-4]): the S5 entry of a reset cycle writes; the entries
  in S2 to S4 are removed at its edge; the control state and the hazard
  slot history are cleared (#125). The register files keep their contents.
- **`busy`** is the OR of an entry in S2 to S5, NOP slots left and
  `loop_active` ([TOP-IF-7]).
- **Reports** (`rule-break`), in the cycle of the violating slot or write:
  [TOP-HAZ-3] (a source written by one of the 2 slots before) and
  [TOP-HAZ-6] (a column stored by one of the 3 slots before), counted in
  slots since the last reset; [TOP-ISA-6] and [TOP-ISA-7], the run-time
  checks of the guide's "JUMP rules: the text and the run" (#145), using
  `loop_set_pc` and the HOLD slot; [TOP-ISA-14] (an illegal JUMP);
  [TOP-IF-6] (a configuration write that [TOP-IF-8] ignores); [TOP-IF-13]
  (a trigger or configuration write before the first reset has ended).
- **`CycleOut.operand_reads`**: every operand value an instruction reads in
  the cycle (S2 sources, MAC's S4 accumulator), with the slot's cycle and
  PC. It is what #119's NaN check needs (the #159 PR body, "For #119"), and
  the cycle tests check each spec table's reads with it.
- **`CycleOut.in_flight`**: (stage, slot PC) of the entries in S2 to S5, a
  trace for [TOP-PIPE-4] and the busy tables.

**The tests** (`src/top/dv/unit/test_model_cycle.py`, `test_model_hazards.py`,
`test_model_ports.py`) take every expected value from the spec. The worked
pipeline tables of the theory of operation (cases A, B, D, E, F, J, K), its
distance sweep and the [TOP-IF-7] tables of interfaces.md (cases P, Q, S)
are read from the text at run time (`unit/model_cycle_cases.py`), and
`cycle_util.run_trace` checks every cell the table states: the slot, each
S2 read and its value, MAC's S4 read, the S5 write (and no write where S5
shows none), and the "after the edge" column through the debug port. The
cases the spec gives in prose (C, G, H, H′, I, L, L′, R, T) and the sweeps
are written in the tests from the rules. "Equals in-order execution" is
`Model(inorder=True)` on the same stimulus.

All of #114's tests now run on the cycle level and pass unchanged, except
that they expect the new reports: the guide's cases 6 to 9 make
[TOP-ISA-14], [TOP-ISA-6] and [TOP-ISA-7] reports, an out-of-range JUMP in
`test_illegal_classes` a [TOP-ISA-14] report, and the configuration write
with a trigger in `test_written_flags` a [TOP-IF-6] report.

## 1. Worked examples

Toy 1 is case A of the theory of operation as `test_hazard_cases` runs it:
`run_trace` drives the table's cycles and compares each cell, and the table
below prints, for each cycle, what the model drove next to what the spec's
table states. Toy 2 is case B, a broken [TOP-HAZ-3]: the read meets the
older write in flight (1.0, so GRF_B[2] = 2.0), and the model reports the
break in the ADD's slot cycle. Toy 3 is case G of `test_exit_loop_cleared`.
Toy 4 is the register half of `test_hazard_reset_count`.

### Toy 1: case A, [TOP-HAZ-1] at the [TOP-HAZ-3] limit

Program: {0: 'MOV GRF_A[1], SRF_M[1]', 1: 'NOP 2', 2: 'ADD GRF_B[2], GRF_A[1], GRF_A[1]'}. Before it: GRF_A[1] = 0.5, SRF_M[1] = 2.

| Table cycle | Model cycle | Inputs | S1: slot | In S2 to S5 | S2 reads (model) | S2 reads (spec) | S5 write (model) | S5 write (spec) |
|---|---|---|---|---|---|---|---|---|
| 1 | 7 | trigger | PC 0 OP | – | – | – | – | – |
| 2 | 8 | trigger | PC 1 NOP | S2: PC 0 | PC 0 SRF_M[1] = 2 | PC 0 SRF_M[1] = 2 | – | – |
| 3 | 9 | trigger | PC 1 NOPSLOT | S2: PC 1, S3: PC 0 | – | – | – | – |
| 4 | 10 | trigger | PC 2 OP | S2: PC 1, S3: PC 1, S4: PC 0 | – | – | – | – |
| 5 | 11 | idle | – | S2: PC 2, S3: PC 1, S4: PC 1, S5: PC 0 | PC 2 GRF_A[1] = 2; PC 2 GRF_A[1] = 2 | PC 2 GRF_A[1] = 2 | GRF_A[1] ← 2 | PC 0: GRF_A[1] ← 2 |
| 6 | 12 | idle | – | S3: PC 2, S4: PC 1, S5: PC 1 | – | – | – | – |
| 7 | 13 | idle | – | S4: PC 2, S5: PC 1 | – | – | – | – |
| 8 | 14 | idle | – | S5: PC 2 | – | – | GRF_B[2] ← 4 | PC 2: GRF_B[2] ← 4 |

Rule-break reports: none.

The ADD's S2 read in cycle 5 meets the MOV's S5 write and gets 2.0 through
write-through; GRF_B[2] = 4.0 in cycle 8. The NOP's two slots are entries
too (`In S2 to S5`), carrying nothing. The test also checks the "GRF_A[1]
after the edge" column through the debug port each cycle.

### Toy 2: case B, a broken [TOP-HAZ-3] ([TOP-HAZ-5])

Program: {0: 'MOV GRF_A[1], SRF_M[0]', 1: 'MOV GRF_A[1], SRF_M[1]', 2: 'NOP 1', 3: 'ADD GRF_B[2], GRF_A[1], GRF_A[1]'}. Before it: GRF_A[1] = 0.5, SRF_M[0] = 1, SRF_M[1] = 2.

| Table cycle | Model cycle | Inputs | S1: slot | In S2 to S5 | S2 reads (model) | S2 reads (spec) | S5 write (model) | S5 write (spec) |
|---|---|---|---|---|---|---|---|---|
| 1 | 9 | trigger | PC 0 OP | – | – | – | – | – |
| 2 | 10 | trigger | PC 1 OP | S2: PC 0 | PC 0 SRF_M[0] = 1 | PC 0 SRF_M[0] = 1 | – | – |
| 3 | 11 | trigger | PC 2 NOP | S2: PC 1, S3: PC 0 | PC 1 SRF_M[1] = 2 | PC 1 SRF_M[1] = 2 | – | – |
| 4 | 12 | trigger | PC 3 OP | S2: PC 2, S3: PC 1, S4: PC 0 | – | – | – | – |
| 5 | 13 | idle | – | S2: PC 3, S3: PC 2, S4: PC 1, S5: PC 0 | PC 3 GRF_A[1] = 1; PC 3 GRF_A[1] = 1 | PC 3 GRF_A[1] = 1 | GRF_A[1] ← 1 | PC 0: GRF_A[1] ← 1 |
| 6 | 14 | idle | – | S3: PC 3, S4: PC 2, S5: PC 1 | – | – | GRF_A[1] ← 2 | PC 1: GRF_A[1] ← 2 |
| 7 | 15 | idle | – | S4: PC 3, S5: PC 2 | – | – | – | – |
| 8 | 16 | idle | – | S5: PC 3 | – | – | GRF_B[2] ← 2 | PC 3: GRF_B[2] ← 2 |

Rule-break reports: [('TOP-HAZ-3', 12, 'ADD GRF_B[2], GRF_A[1], GRF_A[1]: GRF_A[1] written by PC 1, 2 slot(s) earlier')].

### Toy 3: case G, EXIT with a loop active ([TOP-ISA-5])

The host sequence of case G (PR #160, #155): after two triggers the host
waits for `busy` = 0 and rewrites CRF[1] and CRF[2]; step 3 takes the new
`JUMP -2, 1` (loop active), step 4 issues the EXIT in the loop's body,
which clears the loop state; `busy` falls 5 cycles after it, the host loads
the second kernel and its MOV runs 3 times. The rows are the test's own
steps; the test compares each slot and loop state with the bankside column
of the PR's table, typed into the test (the guide text isn't on `main`
yet). Section 3 shows the same steps with EXIT keeping the loop state.

| Step | Host | Slot issued | Loop state after | busy |
|---|---|---|---|---|
| 1 | trigger | PC 0 OP | active 0 | 0 |
| 2 | trigger | PC 1 OP | active 0 | 1 |
| – | 5 idle cycles |  |  | 1 1 1 1 0 |
| – | CRF[1] ← `EXIT` | takes effect |  | 0 |
| – | CRF[2] ← `JUMP -2, 1` | takes effect |  | 0 |
| 3 | trigger | PC 0 OP (JUMP at PC 2) | active 1, cnt 0 | 0 |
| 4 | trigger | PC 1 EXIT | active 0 | 1 |
| – | 5 idle cycles |  |  | 1 1 1 1 0 |
| – | CRF[0] ← `MOV GRF_A[0], EVEN_BANK` | takes effect |  | 0 |
| – | CRF[1] ← `JUMP -1, 2` | takes effect |  | 0 |
| – | CRF[2] ← `EXIT` | takes effect |  | 0 |
| 5 | trigger | PC 0 OP | active 0 | 0 |
| 6 | trigger | PC 0 OP (JUMP at PC 1) | active 1, cnt 1 | 1 |
| 7 | trigger | PC 0 OP (JUMP at PC 1) | active 1, cnt 0 | 1 |
| 8 | trigger | PC 2 EXIT (JUMP at PC 1) | active 0 | 1 |

### Toy 4: counting slots across a reset

The register pair of `test_hazard_reset_count`: P = `MOV GRF_A[1], SRF_M[0]`
(GRF_A[1] 0.5 → 2.0), C = `MOV GRF_A[7], GRF_A[1]`, *k* slots apart, one
reset cycle placed before the slots, between them, or 1 to 4 cycles after
C. The test computes each cell from the rules: a report exactly when the
reset is not between the slots and *k* < 3; C reads 2.0 exactly when P's
write happens (no reset cycle before its S5 cycle, P + 4) and its S5 cycle
is no later than C's S2 cycle; C writes exactly when its own S5 cycle is
not after the reset. The bank pair is checked the same way with *k* < 4.

| k | reset | report | consumer reads | consumer writes |
|---|---|---|---|---|
| 1 | before the slots | TOP-HAZ-3 in C's slot cycle | 0.5 | yes |
| 1 | between the slots | – | 0.5 | yes |
| 1 | 1 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 1 | 2 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 1 | 3 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 1 | 4 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | yes |
| 2 | before the slots | TOP-HAZ-3 in C's slot cycle | 0.5 | yes |
| 2 | between the slots | – | 0.5 | yes |
| 2 | 1 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 2 | 2 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 2 | 3 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | no (removed) |
| 2 | 4 cycle(s) after C | TOP-HAZ-3 in C's slot cycle | 0.5 | yes |
| 3 | before the slots | – | 2 | yes |
| 3 | between the slots | – | 0.5 | yes |
| 3 | 1 cycle(s) after C | – | 2 | no (removed) |
| 3 | 2 cycle(s) after C | – | 2 | no (removed) |
| 3 | 3 cycle(s) after C | – | 2 | no (removed) |
| 3 | 4 cycle(s) after C | – | 2 | yes |
| 4 | before the slots | – | 2 | yes |
| 4 | between the slots | – | 2 | yes |
| 4 | 1 cycle(s) after C | – | 2 | no (removed) |
| 4 | 2 cycle(s) after C | – | 2 | no (removed) |
| 4 | 3 cycle(s) after C | – | 2 | no (removed) |
| 4 | 4 cycle(s) after C | – | 2 | yes |

## 2. Results: PASS

`.venv/bin/python -m pytest src/top/dv/unit --seed 1`: **192 passed** in
about 55 s locally (Python 3.12.3, pytest 9.2.0, NumPy 2.5.1; the
`anemos`-marked tests ran, since the ANEMOS build is present here). The 37
runs of the three new files take about 6 to 9 s. They also pass with
`--seed 2` to `6`, `7`, `99`, `2024` and `31337`. The CI run and its time
are in the PR.

| Test | What it checks | IDs | Result |
|---|---|---|---|
| `test_timing_one_instruction` | 16 instructions, one of each kind and path: the write in *c* + 4 only, to the destination (a store to its own trigger's address); NOP, EXIT, an illegal word write nothing; cases H, H′, I: writes in cycles 5 and 6, in program order | [TOP-PIPE-1], [TOP-ARCH-4], [TOP-ARCH-8] | pass |
| `test_every_slot_entry` | OP, ILL, NOP, NOPSLOT, OP twice through a JUMP, HOLD, EXIT: each slot in S2 to S5 in the next 4 cycles, the JUMPs none, bubbles none (10 runs, 9 with random bubbles); `busy` | [TOP-PIPE-4], [TOP-PIPE-2], [TOP-ISA-4], [TOP-ISA-27], [TOP-IF-1], [TOP-IF-7] | pass |
| `test_random_inorder` | 80 random legal programs with random bubbles and columns: no report; the same registers, bank columns and write sequence as `Model(inorder=True)`; each write 4 cycles after its slot | [TOP-PIPE-1], [TOP-PIPE-2], [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ARCH-3] | pass |
| `test_hazard_cases` (A, D) | the tables, cell by cell | [TOP-HAZ-1], [TOP-HAZ-2], [TOP-HAZ-3], [TOP-HAZ-4], [TOP-ARCH-11] | pass |
| `test_hazard_sweep` (*k* = 1 to 4) | 8 S2 producers and 6 accumulator producers against the sweep table read from the text; reports | [TOP-HAZ-1] to [TOP-HAZ-4] | pass |
| `test_haz5_broken` | case B from its table, case C; 60 random rule-breaking programs: every S2 read is the newest write with an S5 cycle no later, one report per violating slot | [TOP-HAZ-5], [TOP-HAZ-3] | pass |
| `test_bank_hazard_cases` (E, F) | the tables, cell by cell; F's report | [TOP-HAZ-6], [TOP-HAZ-7], [TOP-IF-3] | pass |
| `test_bank_hazards` (each bank) | case G; *k* = 1 to 6 with a load and an ALU bank source, the same column and another | [TOP-HAZ-6], [TOP-HAZ-7], [TOP-IF-3] | pass |
| `test_hazard_reset_cases` (J, K) | the tables, cell by cell; no report | [TOP-HAZ-3], [TOP-IF-4] | pass |
| `test_hazard_reset_bank_cases` | cases L and L′ | [TOP-HAZ-6], [TOP-IF-4] | pass |
| `test_hazard_reset_count` (register, bank) | 24 placements each, as toy 4 | [TOP-HAZ-3], [TOP-HAZ-5], [TOP-HAZ-6], [TOP-HAZ-7], [TOP-IF-4] | pass |
| `test_three_grfb_ports` | two S2 reads and an S4 read of three GRF_B entries in one cycle, with and without an S5 write to one | [TOP-ARCH-10] | pass |
| `test_rule_reports` | each reported rule broken once: one report, in its cycle | [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14], [TOP-IF-6], [TOP-IF-13] | pass |
| `test_busy_cases` (P, Q, S) | the tables read from interfaces.md: slot, entries, NOP slots left, `busy`; a configuration write in each row | [TOP-IF-7], [TOP-IF-8], [TOP-IF-6], [TOP-PIPE-4], [TOP-ISA-12] | pass |
| `test_busy_loop_and_stop` | cases R and T | [TOP-IF-7], [TOP-IF-4] | pass |
| `test_busy_falling_edge` | 40 random trigger and reset sequences: `busy` from the trigger and reset cycles alone | [TOP-IF-7] | pass |
| `test_err_illegal_timing` | set from the cycle after; sticky; cleared by reset, also with a trigger in the reset cycle; HOLD leaves it 0 | [TOP-ISA-24], [TOP-IF-4], [TOP-ISA-27] | pass |
| `test_reset_in_flight` | S5 writes in the reset cycle (register, bank), S2 to S4 don't; inside a loop and a NOP | [TOP-IF-4], [TOP-IF-3], [TOP-ARCH-5], [TOP-PIPE-4] | pass |
| `test_trigger_in_reset` | one and two triggers in reset cycles, at a bank load and an illegal word | [TOP-IF-1], [TOP-IF-2], [TOP-IF-4] | pass |
| `test_first_reset` | 0 to 8 cycles before the first reset, with and without a trigger in it | [TOP-IF-13], [TOP-ARCH-9], [TOP-ARCH-5] | pass |
| `test_cfg_writes` | 8 × 32 selects and indices | [TOP-IF-5], [TOP-IF-9], [TOP-IF-10], [TOP-ARCH-4] | pass |
| `test_cfg_ignored` | every select while busy and with a trigger; the *c* + 2, *c* + 4, *c* + 5 case; S5 write in the same cycle | [TOP-IF-8], [TOP-IF-6] | pass |
| `test_dbg_reads` | every select and index; write-through of both writers | [TOP-IF-11], [TOP-IF-12], [TOP-IF-9], [TOP-HAZ-1] | pass |
| `test_bank_ports` | `bank_rd` in S1, `bank_wr` in S5 at the store's own address | [TOP-ARCH-6], [TOP-ARCH-8], [TOP-IF-2], [TOP-IF-3] | pass |
| `test_bank_model` | `bank.py` alone | [TOP-IF-2], [TOP-IF-3], [TOP-IF-13] | pass |
| `test_exit_loop_cleared` (G, H) | toy 3 | [TOP-ISA-5], [TOP-IF-6], [TOP-IF-7], [TOP-IF-8] | pass |

## 3. The checks can fail

`model_faults.py` puts one fault at a time into the source of the model
(`model.py`, `model_core.py`, `bank.py`, ...), in memory only, and runs
every model unit test (`test_model_*.py`) at `--seed 1`. The cycle level's
faults are below; each is a plausible misreading of the spec, an option
the spec weighed and rejected, or a missing report. All are caught, and the
script exits 1 if one isn't. The functional core's faults, run by the same
script on the same tests, are on [model.md](model.md#3-the-checks-can-fail).

no fault: 81 passed in 109.20s (0:01:49)

| Fault | What it breaks | Tests that fail |
|---|---|---|
| `exit_keeps_loop` | EXIT leaves the loop state (ANEMOS), not cleared ([TOP-ISA-5]) | `test_exit_loop_cleared` |
| `write_in_s4` | every write in S4, 3 cycles after the slot, not S5 ([TOP-PIPE-1]) | `test_bank_hazard_cases`, `test_bank_hazards`, `test_bank_ports`, `test_cfg_ignored`, `test_dbg_reads`, `test_haz5_broken`, `test_hazard_cases`, `test_hazard_reset_cases`, `test_hazard_reset_count`, `test_random_inorder`, `test_reset_in_flight`, `test_three_grfb_ports`, `test_timing_one_instruction` |
| `no_s2_write_through` | S2 reads don't see the S5 write of their cycle ([TOP-HAZ-1]) | `test_guide_kernels`, `test_haz5_broken`, `test_hazard_cases`, `test_hazard_reset_count`, `test_hazard_sweep`, `test_illegal_classes`, `test_random_inorder`, `test_three_grfb_ports` |
| `no_acc_bypass` | MAC's S4 accumulator read doesn't see the S5 write ([TOP-HAZ-2]) | `test_control_exit`, `test_control_jump_table`, `test_guide_kernels`, `test_hazard_cases`, `test_hazard_sweep`, `test_illegal_classes`, `test_mac`, `test_random_inorder` |
| `bank_addr_late` | a store to the address of a later trigger, not its own ([TOP-ARCH-8]) | `test_bank_hazards`, `test_bank_ports`, `test_copy_bits_exhaustive`, `test_guide_kernels`, `test_random_inorder`, `test_relu_exhaustive` |
| `bank_read_first` | the v1 bank samples a read before the write on the same edge ([TOP-IF-3]) | `test_bank_hazard_cases`, `test_bank_hazards`, `test_bank_model`, `test_hazard_reset_count`, `test_random_inorder` |
| `reset_drops_s5` | the entry in S5 in a reset cycle doesn't write ([TOP-IF-4]) | `test_hazard_reset_bank_cases`, `test_hazard_reset_cases`, `test_hazard_reset_count`, `test_reset_in_flight` |
| `trig_in_reset` | a trigger in a reset cycle is a slot ([TOP-IF-1]) | `test_trigger_in_reset` |
| `busy_trig` | busy also 1 in the trigger's cycle, option (1b) ([TOP-IF-7]) | `test_busy_cases`, `test_busy_falling_edge`, `test_cfg_ignored`, `test_every_slot_entry` |
| `busy_writers_only` | only entries that write count for busy, option (2b) ([TOP-IF-7]) | `test_busy_cases`, `test_busy_falling_edge`, `test_busy_loop_and_stop`, `test_cfg_ignored`, `test_dbg_reads`, `test_every_slot_entry`, `test_exit_loop_cleared` |
| `haz3_limit_2` | [TOP-HAZ-3] reported only at 1 slot, not below 3 | `test_haz5_broken`, `test_hazard_reset_count`, `test_hazard_sweep` |
| `haz6_limit_3` | [TOP-HAZ-6] reported only below 3 slots, not below 4 | `test_bank_hazard_cases`, `test_bank_hazards`, `test_hazard_reset_count`, `test_rule_reports` |
| `count_across_reset` | the hazard slot count goes on across a reset, option (a) of #125 | `test_hazard_reset_bank_cases`, `test_hazard_reset_cases`, `test_hazard_reset_count` |
| `isa6_any_jump` | [TOP-ISA-6] reported for every JUMP resolved with loop_active = 1, its own too | `test_control_jump_broken`, `test_control_jump_table`, `test_exit_loop_cleared`, `test_guide_kernels`, `test_random_inorder`, `test_rule_reports` |
| `no_isa6_report` | no [TOP-ISA-6] report | `test_control_jump_broken`, `test_rule_reports` |
| `no_isa7_report` | no [TOP-ISA-7] report | `test_control_jump_broken`, `test_rule_reports` |
| `no_if6_report` | no [TOP-IF-6] report for an ignored configuration write | `test_busy_cases`, `test_cfg_ignored`, `test_rule_reports`, `test_written_flags` |

`exit_keeps_loop` was the fault no test of #114 could catch. With cases G
and H it is caught: here is case G with EXIT keeping the loop state
(`model_cycle_toy.py G-fault`). The EXIT in step 4 leaves `loop_active` =
1, `busy` stays 1, and the host's writes of the second kernel are ignored:

| Step | Host | Slot issued | Loop state after | busy |
|---|---|---|---|---|
| 1 | trigger | PC 0 OP | active 0 | 0 |
| 2 | trigger | PC 1 OP | active 0 | 1 |
| – | 5 idle cycles |  |  | 1 1 1 1 0 |
| – | CRF[1] ← `EXIT` | takes effect |  | 0 |
| – | CRF[2] ← `JUMP -2, 1` | takes effect |  | 0 |
| 3 | trigger | PC 0 OP (JUMP at PC 2) | active 1, cnt 0 | 0 |
| 4 | trigger | PC 1 EXIT | active 1, cnt 0 | 1 |
| – | 5 idle cycles |  |  | 1 1 1 1 1 |
| – | CRF[0] ← `MOV GRF_A[0], EVEN_BANK` | ignored, TOP-IF-6 report |  | 1 |
| – | CRF[1] ← `JUMP -1, 2` | ignored, TOP-IF-6 report |  | 1 |
| – | CRF[2] ← `EXIT` | ignored, TOP-IF-6 report |  | 1 |

`test_exit_loop_cleared` fails at step 4, on the loop state after the
EXIT, before it gets to `busy` and the second kernel. As pytest prints it
(`.venv/bin/python src/top/dv/doc/model_faults.py exit_keeps_loop`,
trimmed to case G):

```
__________________________ test_exit_loop_cleared[G] ___________________________
src/top/dv/unit/test_model_cycle.py:619: in test_exit_loop_cleared
    slot(want)
src/top/dv/unit/test_model_cycle.py:608: in slot
    assert (x.kind, x.pc, x.jump_pc, x.loop_active) == want[:4], (case, want, x)
E   AssertionError: ('G', ('EXIT', 1, None, 0, None), Slot(cycle=15, kind='EXIT', pc=1, word=536870912, jump_pc=None, hold_pc=None, pc_after=0, loop_active=1, loop_cnt=0, nop_cnt=0, row=0, col=3))
E   assert ('EXIT', 1, None, 1) == ('EXIT', 1, None, 0)
------------------------------------ rerun -------------------------------------
.venv/bin/python -m pytest 'src/top/dv/unit/test_model_cycle.py::test_exit_loop_cleared[G]' --seed 1
```

## Decisions

All are **[bankside]**, DV's own; the PR lists the options weighed.

- **`Model()` is the cycle level.** The plan's sketch has no `inorder`
  argument: the reference model is the cycle level. The stand-in stays as
  `Model(inorder=True)`. #114's tests run on the cycle level, which checks
  it on every one of their programs.
- **The model reports [TOP-ISA-14] and [TOP-IF-13] too.** The guide's
  "Programming rules" says the reference model reports each rule, and its
  JUMP-rules section says an illegal JUMP "is reported under [TOP-ISA-14]
  only". The plan had listed five reported rules and said illegal
  instructions are not reports; both now name the exception.
- **A read in a reset cycle by an entry the reset removes** makes no
  `unwritten-read` report. Case J's table shows the read happening; its
  value reaches no output, so predicting goes on.
- **A [TOP-IF-6] report for any `cfg_wr_en` = 1** with `busy` = 1 or
  `trig_valid` = 1, also with an unused select or index: the rule is about
  the host writing, and the gate is on `cfg_wr_en`.
- **A [TOP-IF-13] report for a trigger only outside a reset cycle**: a
  trigger in a reset cycle is ignored by [TOP-IF-1], which defines it.
  Item 5 of [TOP-IF-13] can be read to cover a trigger in the first reset
  cycle too: spec gap #161.
- **The cases the spec gives as tables are read from the text**, the ones
  it gives in prose are written in the tests. Cases G and H of #155 are
  written in the test because PR #160 has not merged.
- **Two tests were split** from the plan's rows so the tables and the
  prose cases each have their own test: `test_bank_hazard_cases` (E, F),
  `test_hazard_reset_cases` (J, K), `test_hazard_reset_bank_cases` (L, L′),
  `test_busy_loop_and_stop` (R, T). `test_exit_loop_cleared` is new (#155).

## Not verified

- **Only against the spec and the in-order stand-in.** There is no RTL for
  `top` yet; VER-1 is M4.
- **Cases G and H** are typed into the test from PR #160's tables; once it
  merges they could be read from the guide.
- **The random tests are samples**: 80 legal programs against the
  stand-in, 60 rule-breaking ones for [TOP-HAZ-5], 40 sequences for
  `busy`, at each seed.
- **`operand_reads` for #119** is checked here only through the spec's
  tables and the random [TOP-HAZ-5] check; #119 wires it to the NaN check.
  A smoke run of 40 translated kernels' bankside streams through the cycle
  level made no rule-break report (not a test; #119's
  `test_tr_nop_insertion` is where it belongs).
- **The CI run's time** is in the PR, not on this page.

## Requirements

Each test's IDs are in the table in section 2. The system testplan's
[testplan.yaml](../testplan.yaml) maps every top-level ID to its tests
(#120; see the unit testplan's
[Requirement coverage](../unit_testplan.md#requirement-coverage)).
