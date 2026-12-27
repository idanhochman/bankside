# The ANEMOS translator, host streams, exclusions report and runner

Owner: DV. Task #118, the groundwork of [VER-2] (RTL against ANEMOS). This page
shows that the code turns an ANEMOS kernel into a bankside kernel and two
command streams, refuses every kernel it can't translate by name and reason,
and runs the kernel on ANEMOS for its ordered bank writes; that its unit
tests pass; and that they catch faults put into the code on purpose.

The rules come from the system testplan's
[ANEMOS kernel translation (VER-2)](../README.md#anemos-kernel-translation-ver-2)
and the unit testplan's
[Translator, streams and runner](../unit_testplan.md#translator-streams-and-runner).
The code was written from the spec only. ANEMOS is run, never read: the
facts about it come from the spec and from the probes of
[anemos_probes.md](anemos_probes.md). There is no RTL for `top` yet, so this
page has no RTL waveform. Its one waveform is of ANEMOS running the toy
kernel.

All results on this page are at commit `615510f`.

[VER-2]: ../README.md#three-independent-checks

## What the code does

| File | What it does |
|---|---|
| [env/anemos_translate.py](../env/anemos_translate.py) | `translate(kernel, rng)`: each ANEMOS word rewritten field by field (`translate_word`), the static exclusions, ANEMOS's run (one command per cycle, a command per JUMP fetch), the exclusions computed from ANEMOS's read and write cycles, NOP insertion for [TOP-HAZ-3] and [TOP-HAZ-6], JUMPs recomputed, the bank both sides start from. `Exclusions`: the report |
| [env/anemos_stream.py](../env/anemos_stream.py) | `anemos_stream(tr)`: host loads, the CRF, then one PIM command per cycle (WR for a store, RD with the column's lanes for a load); `bankside_stream(tr)`: configuration writes, then one trigger per bankside slot with ANEMOS's (row, column) for the same instruction |
| [env/anemos_runner.py](../env/anemos_runner.py) | `run(tr, timeout, nan_check)`: writes ANEMOS's command file, runs `pim-cores`, checks that ANEMOS's decoder saw the predicted (PC, word) at every command, and returns the bank writes in order. It keeps the bank that `pim-cores` doesn't have |
| [unit/test_translate.py](../unit/test_translate.py) | 18 tests, 44 cases (27 of them the kernels of `test_tr_exclusions`), plain pytest, in CI |
| [unit/test_anemos_runner.py](../unit/test_anemos_runner.py) | 9 tests, marker `anemos`. They need the local ANEMOS build and skip themselves without it, so CI runs none of them |
| [unit/anemos_util.py](../unit/anemos_util.py) | test helpers: kernels written in the guide's syntax and encoded by the probes' ANEMOS encoder (`probe_lib.word`), random kernels, ANEMOS's control flow by the probes' model (`ctrl_model.py`), and a [TOP-HAZ-6] check of its own |
| [doc/anemos_toy.py](anemos_toy.py), [doc/anemos_translate_faults.py](anemos_translate_faults.py) | this page's toy example, and the faults |

**A kernel** is a name, its words in ANEMOS's layout, the host's register
loads, the bank columns it starts from, and one (row, column) per ANEMOS
command other than a JUMP fetch, in execution order (`NOP n` has *n*). A
column the kernel reads but doesn't give is filled from the seed with finite
values. The fill never holds a NaN, so it can't make ANEMOS stop on its own.

**Exclusions.** `translate` lists every reason it finds, each with the spec
rule from the VER-2 table:

| When | Reasons (key: rule) |
|---|---|
| from the words alone | `index>7`, `aam`, `reserved-code`, `illegal`: [TOP-ISA-2]; `mad-src2`: [TOP-ISA-23]; `jump-range`: [TOP-ISA-26]; `jump-imm1-0`: [TOP-ISA-13]; `nop0`: [TOP-ISA-12]; `isa-6`, `isa-7` (the assembler's text rules); `mad-bank-grfb`: [TOP-ISA-19]; `fill`: [TOP-ISA-16]; `too-long` (over 32 words) |
| from ANEMOS's run | `no-exit`, `exit-loop-active`: [TOP-ISA-5]; `unwritten-read`: [TOP-ARCH-5] |
| from ANEMOS's read and write cycles (the timing table of the theory of operation) | `grfb-port`, `shared-port`: [TOP-ARCH-10] (two instructions read one file in one cycle at different entries; SRF_M and SRF_A count as one file; the port isn't looked at); `write-merge`, `write-order`: [TOP-PIPE-1]; `early-read`, `late-read`: [TOP-HAZ-1] (new in #118, see Decisions); `bank-raw`: [TOP-HAZ-6] (a column read fewer than 4 commands after a store to it) |
| after NOP insertion | `too-long` |
| at run time (the runner, or #119) | `nan-timeout`: [TOP-FP-6] |

## 1. Toy example

One kernel through every step, printed by
`.venv/bin/python src/top/dv/doc/anemos_toy.py` at `615510f`. The kernel
loads a column, doubles it with an ADD, stores it back to the same column,
and loops twice more. Each pass reads what the previous pass stored. The
gaps are as short as ANEMOS's own timing allows, which is shorter than
bankside's.

```
1. The kernel, in ANEMOS's layout (the probes' encoder), and each word translated

   PC  ANEMOS word  instruction                          bankside word
    0  0x41000000   MOV GRF_A[0], EVEN_BANK              0x41000000
    1  0x00000800   NOP 1                                0x00000800
    2  0x80000400   ADD GRF_A[1], GRF_A[0], GRF_A[0]     0x80000100
    3  0x00000800   NOP 1                                0x00000800
    4  0x48000020   MOV EVEN_BANK, GRF_A[1]              0x48000010
    5  0x00001800   NOP 3                                0x00001800
    6  0x10003002   JUMP -6, 2                           0x10003002
    7  0x20000000   EXIT                                 0x20000000

2. ANEMOS's run, one command per cycle, with the read and write cycles of the timing table

   cmd  PC  kind  reads (cycle file[i])               write lands
     0   0  exec  -                                   1 GRF_A[0]
     1   1  exec  -                                   -
     2   2  exec  2 GRF_A[0], 2 GRF_A[0]              3 GRF_A[1]
     3   3  exec  -                                   -
     4   4  exec  4 GRF_A[1]                          -
     5   5  exec  -                                   -
     6   5  wait  -                                   -
     7   5  wait  -                                   -
     8   6  jump  -                                   -
     9   0  exec  -                                   10 GRF_A[0]
    10   1  exec  -                                   -
    11   2  exec  11 GRF_A[0], 11 GRF_A[0]            12 GRF_A[1]
    12   3  exec  -                                   -
    13   4  exec  13 GRF_A[1]                         -
    14   5  exec  -                                   -
    15   5  wait  -                                   -
    16   5  wait  -                                   -
    17   6  jump  -                                   -
    18   0  exec  -                                   19 GRF_A[0]
    19   1  exec  -                                   -
    20   2  exec  20 GRF_A[0], 20 GRF_A[0]            21 GRF_A[1]
    21   3  exec  -                                   -
    22   4  exec  22 GRF_A[1]                         -
    23   5  exec  -                                   -
    24   5  wait  -                                   -
    25   5  wait  -                                   -
    26   6  jump  -                                   -
    27   7  exec  -                                   -
   -> no read port shared, no two writes in one cycle, no write out of order, every read after
      the write it needs has landed, every column read 4 or more commands after a store to it:
      no exclusion (tr.reasons = [])

3. NOP insertion: the first [TOP-HAZ-3] or [TOP-HAZ-6] break along bankside's run, fixed, again

   TOP-HAZ-3: word 2 (ADD GRF_A[1], GRF_A[0], GRF_A[0]) reads GRF_A[0] 2 slot(s) after PC 0: 1 slot(s) short -> NOP in front of it
   TOP-HAZ-3: word 4 (MOV EVEN_BANK, GRF_A[1]) reads GRF_A[1] 2 slot(s) after PC 2: 1 slot(s) short -> NOP in front of it
   no break left
   pads: [0, 0, 1, 0, 1, 0, 0, 0]

   bankside program (JUMP recomputed: it lands on the same word, at the NOP in front of it if any)
   PC  0  0x41000000  MOV GRF_A[0], EVEN_BANK            kernel PC 0
   PC  1  0x00000800  NOP 1                              kernel PC 1
   PC  2  0x00000800  NOP 1                              inserted
   PC  3  0x80000100  ADD GRF_A[1], GRF_A[0], GRF_A[0]   kernel PC 2
   PC  4  0x00000800  NOP 1                              kernel PC 3
   PC  5  0x00000800  NOP 1                              inserted
   PC  6  0x48000010  MOV EVEN_BANK, GRF_A[1]            kernel PC 4
   PC  7  0x00001800  NOP 3                              kernel PC 5
   PC  8  0x10004002  JUMP -8, 2                         kernel PC 6
   PC  9  0x20000000  EXIT                               kernel PC 7
   assembler's rule check on it: no finding

4. The streams: ANEMOS 28 commands (one per JUMP fetch, one per NOP cycle), bankside 31 triggers

   ANEMOS                                      | bankside
    13 RD bank 0 (100, 7) PC 0 exec +load      | PC 0 (100,7)
    14 RD bank 0 (  0, 0) PC 1 exec            | PC 1 (0,0)
    15 RD bank 0 (100, 7) PC 2 exec            | (inserted NOP slot at (2201,4), PC 2) PC 3 (100,7)
    16 RD bank 0 (  0, 0) PC 3 exec            | PC 4 (0,0)
    17 WR bank 0 (100, 7) PC 4 exec            | (inserted NOP slot at (4179,7), PC 5) PC 6 (100,7)
    18 RD bank 0 (  0, 0) PC 5 exec            | PC 7 (0,0)
    19 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    20 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    21 RD bank 0 (  0, 0) PC 6 jump            | 
    22 RD bank 0 (100, 7) PC 0 exec +load      | PC 0 (100,7)
    23 RD bank 0 (  0, 0) PC 1 exec            | PC 1 (0,0)
    24 RD bank 0 (100, 7) PC 2 exec            | (inserted NOP slot at (8117,28), PC 2) PC 3 (100,7)
    25 RD bank 0 (  0, 0) PC 3 exec            | PC 4 (0,0)
    26 WR bank 0 (100, 7) PC 4 exec            | (inserted NOP slot at (7737,24), PC 5) PC 6 (100,7)
    27 RD bank 0 (  0, 0) PC 5 exec            | PC 7 (0,0)
    28 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    29 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    30 RD bank 0 (  0, 0) PC 6 jump            | 
    31 RD bank 0 (100, 7) PC 0 exec +load      | PC 0 (100,7)
    32 RD bank 0 (  0, 0) PC 1 exec            | PC 1 (0,0)
    33 RD bank 0 (100, 7) PC 2 exec            | (inserted NOP slot at (3439,6), PC 2) PC 3 (100,7)
    34 RD bank 0 (  0, 0) PC 3 exec            | PC 4 (0,0)
    35 WR bank 0 (100, 7) PC 4 exec            | (inserted NOP slot at (7993,1), PC 5) PC 6 (100,7)
    36 RD bank 0 (  0, 0) PC 5 exec            | PC 7 (0,0)
    37 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    38 RD bank 0 (  0, 0) PC 5 wait            | PC 7 (0,0)
    39 RD bank 0 (  0, 0) PC 6 jump            | 
    40 RD bank 0 (  0, 0) PC 7 exec            | PC 9 (0,0)
   host writes before the run: ANEMOS [(1, 'CRF', 0), (2, 'CRF', 1), (3, 'CRF', 2), (4, 'CRF', 3), (5, 'CRF', 4), (6, 'CRF', 5), (7, 'CRF', 6), (8, 'CRF', 7)]

5. The runner on ANEMOS

   status ok, 3 runs of pim-cores (the second and third with the stored columns)
   bank write: bank 0 row 100 col 7 [0x4000, 0x4001, ... 0x400F] (cycle 17)
   bank write: bank 0 row 100 col 7 [0x4400, 0x4401, ... 0x440F] (cycle 26)
   bank write: bank 0 row 100 col 7 [0x4800, 0x4801, ... 0x480F] (cycle 35)
   the column started as [0x3C00, 0x3C01, ... 0x3C0F]: x 2, x 4, x 8
   command file and VCD: src/top/dv/anemos/sim/run/kernels/toy

6. Two kernels excluded, and the report

   VER-2 kernels: 3 given, 1 kept, 2 excluded
   excluded, by reason (a kernel counts once per reason):
         1  index>7           [guide, ANEMOS's layout] an index value above 7
         1  fill              [TOP-ISA-16] FILL (not implemented in ANEMOS)
         1  write-merge       [TOP-PIPE-1] two writes to one register file in one ANEMOS cycle
     case_H:
         write-merge (TOP-PIPE-1) at PC 1: cycle 1: GRF_A[0] of PC 0 and GRF_A[0] of PC 1
     fill:
         fill (TOP-ISA-16) at PC 0: FILL (not implemented in ANEMOS)
         index>7 (guide, ANEMOS's layout) at PC 1: SRC0# = 9
```

How to read it:

- **Part 1** is `translate_word`: the ADD's DST# 1 moves from bits 14–10
  to 10–8 (0x400 to 0x100), and the store's SRC0# 1 from 9–5 to 6–4 (0x20
  to 0x10). `test_tr_fields` and `test_tr_assembler_form` check this on
  random words.
- **Part 2** is ANEMOS's run, where the cycle is the command number. The
  load writes GRF_A[0] at cycle 1 and the ADD reads it at 2, after the write
  has landed. The ADD writes GRF_A[1] at 3 and the store reads it at 4. The
  store at command 4 and the next load of its column at command 9 are 5
  commands apart, the JUMP fetch at 8 included. So nothing is excluded.
  `test_tr_timing_probes` and `test_tr_exclusions` check each window
  against the probes' measured distances.
- **Part 3** is NOP insertion. In bankside the same two reads are only 2
  slots after their producers, and [TOP-HAZ-3] needs 3, so one NOP slot
  goes in front of each reader. The JUMP is recomputed from −6 to −8 and
  still lands on the load. `test_tr_nop_insertion` checks the result with
  the assembler's rule check and a [TOP-HAZ-6] check of the test's own. It
  then takes one slot out of each inserted NOP in turn, and a rule must
  then break.
- **Part 4** is the two streams side by side. ANEMOS has 28 commands,
  among them 3 JUMP fetches and the NOP's wait cycles. bankside has 31
  triggers: no JUMP slots, plus the 6 inserted NOP slots. Every kernel slot
  has the same (row, column) on both sides. The inserted slots have
  addresses from the seed, which they don't use.
- **Part 5** is the runner. `pim-cores` has no bank, so the first run gets
  the column's initial lanes at every load. The runner then feeds the
  stores back and runs again until the loads stop changing, here 3 runs.
  The writes are ×2, ×4, ×8 of the column.
- **Part 6** shows excluded kernels by name, with every reason found, and
  the counts per reason.

![ANEMOS runs the toy kernel's third pass](img/anemos_translate_toy.png)

*Figure 1: the toy kernel's third pass on ANEMOS's `pim-cores`, from the
runner's own run. load: `MOV GRF_A[0], EVEN_BANK` (41000000) at row 100,
column 7. data: in the next cycle, the runner's command file puts the
column's lanes on `even_bus`. They are 0x4400… (4.0), the second pass's
store, not the column's initial 0x3C00…: this is the runner's bank at work.
`grfa_wr_en` writes them into GRF_A[0]. ADD: `ADD GRF_A[1], GRF_A[0],
GRF_A[0]` (80000400), whose write (`grfa_wr_en`, a cycle later) makes 8.0.
store: `MOV EVEN_BANK, GRF_A[1]` (48000020), a WR command; ANEMOS drives
0x4800… (8.0) on `even_bus` in the command's own cycle, and the runner
reads the store there. Source:
[anemos_translate_toy.waves.yaml](img/anemos_translate_toy.waves.yaml), at
`615510f`: `.venv/bin/python src/top/dv/doc/anemos_toy.py`.*

## 2. Results: PASS

From the repo root, at `615510f`:

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest src/top/dv/unit --seed 1` (the CI command), with ANEMOS built | 111 passed in 21.9 s |
| the same without the ANEMOS build (as in CI) | 102 passed, 9 skipped (the runner tests) in 12.6 s; `test_translate.py` takes 2.0 s of it |
| `.venv/bin/python -m pytest src/top/dv/unit/test_translate.py --seed N`, N = 1 to 100 | 44 passed at every seed (the random tests draw from the seed: kernels, addresses, fills) |
| `.venv/bin/python -m pytest src/top/dv/unit/test_anemos_runner.py --seed N`, N = 1 to 5 | 9 passed at every seed, 9.4 s each (3 of the runs hit the 3 s time limit on purpose) |

A failing test prints its rerun line, `.venv/bin/python -m pytest <test> --seed N`.
The first sweep found a fault in the code: see decision 4.

## 3. The checks can fail

[anemos_translate_faults.py](anemos_translate_faults.py) puts one fault at a
time into the translator, the streams, the runner or a test's expected
values. It edits the source in memory for one pytest run, so the files on
disk are never touched. It then runs `test_translate.py` and
`test_anemos_runner.py` at seed 1 and lists the tests that fail. Run with
ANEMOS built, at `615510f`:
`.venv/bin/python src/top/dv/doc/anemos_translate_faults.py`.

| Fault | What it breaks | Tests that fail |
|---|---|---|
| `relu_dropped` | R not moved to bit 12 (dropped) | `test_tr_assembler_form`, `test_tr_fields`, `test_tr_guide_words` |
| `index_unchecked` | an index above 7 not a reason (its low 3 bits kept) | `test_tr_bank_index`, `test_tr_exclusions`, `test_tr_fields`, `test_tr_report_counts` |
| `bank_index_kept` | a bank operand's index copied, not written as 0 ([TOP-ISA-9]) | `test_tr_bank_index`, `test_tr_fields` |
| `mad_src1_zeroed` | MAD's SRC1# zeroed under a bank SRC1 ([TOP-ISA-20]) | `test_tr_assembler_form`, `test_tr_bank_index`, `test_tr_fields` |
| `mac_src2_zero` | MAC's SRC2 left as ANEMOS's 0, not the assembler's 1 | `test_tr_assembler_form`, `test_tr_src2` |
| `nop_imm1_kept` | NOP's IMM1 copied, not written as 0 ([TOP-ISA-25]) | `test_tr_control_imms` |
| `jump_on_word` | a JUMP lands on its target word, past the NOP inserted in front of it | `test_tr_jump_recompute`, `test_tr_nop_insertion`, `test_tr_nop_insertion_bank`, `test_tr_preserves_meaning`, `test_tr_streams` |
| `no_cut_back` | inserted NOPs not cut back | `test_tr_nop_cut_back` |
| `haz3_two` | [TOP-HAZ-3] distance 2, not 3 | `test_tr_nop_cut_back`, `test_tr_nop_insertion` |
| `haz6_off` | [TOP-HAZ-6] not applied in NOP insertion | `test_tr_nop_insertion`, `test_tr_nop_insertion_bank` |
| `acc_as_source` | the MAC accumulator counted as a source ([TOP-HAZ-4] lost) | `test_tr_nop_insertion` |
| `jump_free` | ANEMOS's JUMP fetch takes no command ([TOP-ISA-4]) | `test_runner_jump_commands`, `test_runner_load_store`, `test_tr_nop_insertion_bank`, `test_tr_preserves_meaning`, `test_tr_streams` |
| `nop_long` | NOP n lasts n + 1 slots ([TOP-ISA-12]) | `test_runner_load_store`, `test_runner_nop_cycles`, `test_runner_nop_exit`, `test_runner_read_write_cycles`, `test_tr_exclusion_edges`, `test_tr_exclusions`, `test_tr_nop_insertion`, `test_tr_nop_insertion_bank`, `test_tr_preserves_meaning`, `test_tr_report_counts`, `test_tr_streams`, `test_tr_timing_probes` |
| `loop_extra` | a loop runs once more ([TOP-ISA-3]) | `test_runner_jump_commands`, `test_runner_load_store`, `test_tr_nop_insertion_bank`, `test_tr_preserves_meaning`, `test_tr_streams` |
| `bank_base0` | timing table: a bank operand doesn't delay the reads | `test_runner_read_write_cycles`, `test_tr_exclusions`, `test_tr_report_counts`, `test_tr_timing_probes` |
| `mad_lat1` | timing table: MAD and MAC write after 1 cycle, not 2 | `test_runner_read_write_cycles`, `test_tr_timing_probes` |
| `srf_two_ports` | SRF_M and SRF_A as two read ports (ANEMOS has one) | `test_tr_timing_probes` |
| `acc_port_off` | the GRF_B-port window (MAC accumulator) not applied | `test_tr_exclusions`, `test_tr_report_counts`, `test_tr_timing_probes` |
| `merge_off` | two writes to one file in one cycle not excluded | `test_tr_exclusions`, `test_tr_report_counts`, `test_tr_timing_probes` |
| `order_off` | a younger write landing first not excluded | `test_tr_exclusions`, `test_tr_report_counts`, `test_tr_timing_probes` |
| `early_strict` | a read in the cycle of an older write taken as seeing it (D21) | `test_runner_read_write_cycles`, `test_tr_exclusions`, `test_tr_report_counts` |
| `late_off` | a read after a younger write landed not excluded | `test_runner_read_write_cycles`, `test_tr_exclusions`, `test_tr_report_counts` |
| `bank_raw_3` | ANEMOS's bank window 3 commands, not 4 | `test_tr_exclusions`, `test_tr_report_counts` |
| `unwritten_off` | reads of entries nothing wrote not excluded ([TOP-ARCH-5]) | `test_tr_exclusions`, `test_tr_report_counts` |
| `report_double` | a kernel counted once per reason found, not once per reason | `test_tr_never_silent` |
| `store_as_rd` | a store sent as RD | `test_runner_jump_commands`, `test_runner_load_store`, `test_runner_nop_cycles`, `test_runner_read_write_cycles`, `test_runner_store`, `test_tr_streams` |
| `grf_window_3` | 3 cycles after a host GRF write, not 4 (D17) | `test_runner_catches_wrong_prediction`, `test_runner_jump_commands`, `test_runner_layout`, `test_runner_load_store`, `test_runner_nop_cycles`, `test_runner_nop_exit`, `test_runner_read_write_cycles`, `test_runner_store`, `test_runner_timeout`, `test_tr_streams` |
| `nop_takes_addr` | inserted NOP slots take the kernel's addresses | `test_tr_nop_cut_back`, `test_tr_nop_insertion`, `test_tr_nop_insertion_bank`, `test_tr_streams` |
| `stores_ignored` | a column read after a store gets the first contents (runner's bank) | `test_runner_load_store` |
| `even_bus_only` | the odd bank's store read from the even bus | `test_runner_read_write_cycles`, `test_runner_store` |
| `nan_always` | every time-out taken as a NaN exclusion | `test_runner_timeout` |
| `expect_word` | broken expectation: bit 4 of the guide's bankside words flipped | `test_tr_guide_words` |

All 33 faults are caught (with no fault: 53 passed). The runner's faults (`even_bus_only`, `nan_always`,
`stores_ignored`) are caught only where ANEMOS is built, since the runner
tests skip themselves elsewhere. The runner's prediction check is shown to
fail by `test_runner_catches_wrong_prediction`, which changes the PC of
one predicted command.

## Decisions

Each is **[bankside]**, DV's own.

1. **The runner drives ANEMOS's `pim-cores` with a command file**, the
   `.sci0` route, and not a C++ testbench around one `imc_core`. The
   unit testplan chose the testbench first, with this route as the
   fallback. #112 and #116 have since proven this route on every probe,
   and ANEMOS's default configuration has one unit per pseudo-channel. A
   testbench would only add DV's code between ANEMOS and the check.
   Decision 12 of the unit testplan now says so.
2. **The runner keeps the bank** by running again with the previous run's
   stores, until the loads settle (at most one more run per store). The
   other options weighed:
   - stopping the simulation at each store: `pim-cores` reads its whole
     command file up front, so this isn't possible without changing ANEMOS;
   - refusing kernels that read a column they stored: that would lose
     every loop that works in place, such as the guide's ReLU.
3. **A JUMP lands on the first NOP inserted in front of its target.** The
   NOP's slots are then on every path into the target, the loop's back edge
   included, so a break found on any path is fixed in one place. The other
   option weighed was to land on the target word itself and put pads on the
   back edge separately. That needs a second kind of pad and gains nothing.
4. **NOP insertion fixes the first break along bankside's run, looks
   again, then cuts each NOP back** while both rules still hold. Without
   the cut-back, a pad put in for a loop's back edge can leave an earlier
   pad one slot too long, since the back-edge pad also lengthens the first
   pass. A first version without the cut-back passed at seed 1 but failed
   `test_tr_nop_insertion` at seeds 3, 7 and 8. The cut-back was restored,
   and `test_tr_nop_cut_back` is that case made small. The other option
   weighed was to look for the fewest NOP slots over all placements. That
   is a search, and the rule asks only that every slot be needed.
5. **Reads against writes in ANEMOS's cycles are excluded**
   (`early-read`, `late-read`), a new part of the VER-2 table's
   write-through row. An ANEMOS kernel can read an entry in or before the
   cycle an older write to it lands. Probe D21 shows that such a read gets
   the old value. A kernel can also read after a younger write to the
   entry has landed: for example, a MAD with a bank operand reads its
   SRF_A addend 2 cycles after its command, and a MOV on the next command
   writes that entry at cycle 1. The translated kernel reads in program
   order, so it gets a different value in both cases. The VER-2 table said
   only "the comparison doesn't depend on cycles", which holds only for
   kernels without these cases. The rule follows from the same timing
   table as the #117 windows. Back-to-back MACs into one accumulator, one
   command apart, are excluded by it: the second MAC reads the
   accumulator at cycle 1 after its command, which is the cycle the first
   MAC's write lands. The other option weighed was to keep such kernels
   and let #119's comparison fail on them. That would report a known
   difference as a failure. Both cases were then run on ANEMOS with the
   exclusion switched off (`test_runner_read_write_cycles`), and ANEMOS
   did what the table predicts. Two MACs one command apart give 1 + 1 =
   2.0 where program order gives 3.0, and they give 3.0 one command further
   apart. The MAD gives 1 × 1 + 8 = 9.0, the younger MOV's value, where
   program order gives 2.0.
6. **An index above 7 is a reason only in a field the instruction uses.**
   A bank operand's index field is written as 0 whatever it holds
   ([TOP-ISA-9]), and so is MOV's SRC1#. The VER-2 text now says so.
7. **The NaN verdict is an interface.** `run(..., nan_check=f)` with
   `f(tr) → (bool, detail)`. #119 wires `f` to the reference model (#114's
   `Model`, merged in PR #156; not wired here). Until then every time-out
   is a failure.
8. **The model's parts of `test_tr_nop_insertion` and
   `test_tr_preserves_meaning` are #119's.** No rule-break report on the
   model, and the model's bank writes equal on the translated and original
   kernels: both need the cycle-level model (#115): #114's in-order
   stand-in makes no [TOP-HAZ-3] or [TOP-HAZ-6] reports. Here, the rule checks
   use the assembler and a [TOP-HAZ-6] check of the test's own. Meaning is
   checked on structure: the same kernel instructions, in the same order
   (the assembler's walker against the probes' ANEMOS control model), with
   the same words and addresses.
   **Done in #119**: both tests now also run the model, as planned
   ([vs_anemos.md](vs_anemos.md), section 2). The results and the faults
   table on this page are #118's, at `615510f`, and weren't rerun: the
   model's checks were added next to the old ones, none removed.

## Not verified

- **The timing exclusions are as good as the timing table.** Probes D15,
  D21, D22, D23 and D26 measured it at some distances and operand
  positions. Other distances, other ports, and two arithmetic writes
  meeting in one cycle weren't probed ([anemos_probes.md](anemos_probes.md),
  "Not verified"). `early-read` and `late-read` were run on one case each
  (`test_runner_read_write_cycles`), not swept.
- **`exit-loop-active` is never hit by a test.** A run from PC 0 can reach
  EXIT with `loop_active` = 1 only by breaking [TOP-ISA-6], which is
  excluded first. The check is kept for completeness.
- **The runner's bank** is DV's: `pim-cores` has no bank, so the data a
  load sees is whatever the runner puts in the command file. ANEMOS's own
  bank distance is unknown, which is why `bank-raw` excludes reads fewer
  than 4 commands after a store.
- **The NaN time-out** is a time limit (default 10 s, 3 s in the test) on
  runs that normally take under 1 s, as in probe D4. That a run would never
  finish isn't proven.
- **One ANEMOS configuration**: its default `defs.h`, built with C++17
  ([anemos_build.md](anemos_build.md)).
- **Kernels at scale**: the random kernels are small (up to 8 instructions,
  at most one loop). ANEMOS's own kernel generators are M5.

## Requirements

The unit tests check the DV code's side of these rules, as the
[unit testplan](../unit_testplan.md#requirement-coverage) maps them:
[TOP-ISA-1], [TOP-ISA-2], [TOP-ISA-4], [TOP-ISA-6], [TOP-ISA-7],
[TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-12], [TOP-ISA-13], [TOP-ISA-14],
[TOP-ISA-16], [TOP-ISA-19], [TOP-ISA-20], [TOP-ISA-23], [TOP-ISA-25],
[TOP-ISA-26], [TOP-ARCH-5], [TOP-ARCH-6], [TOP-ARCH-10], [TOP-PIPE-1],
[TOP-HAZ-1], [TOP-HAZ-3], [TOP-HAZ-6], [TOP-FP-6]. None of them is checked
on the RTL here. [VER-2] itself, the comparison, is #119.
