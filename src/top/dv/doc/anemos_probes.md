# ANEMOS probes: what ANEMOS really does on each intended difference

Owner: DV. Task #116; the architect's review of the results is #117, and
the expected values were brought to the settled spec in #147. The
spec lists what bankside does differently from ANEMOS, its second reference
model ([VER-2]), in two tables: the
[differences table](../../doc/programmers_guide.md#differences-from-anemos)
of the programmer's guide and the
[VER-2 table](../README.md#anemos-kernel-translation-ver-2) of the system
testplan. Many of the ANEMOS cells were read from ANEMOS's code, "read, not
run". This page runs a small probe for every row on ANEMOS itself, and
records what ANEMOS does, next to what the spec says it does.

A probe's check is the spec's ANEMOS claim. Where ANEMOS does something
else, the check says DISAGREE, and the disagreement is a spec gap for the
architect. The probes are not tuned to agree.

**History.** The first run, at bankside commit `508c54a` (#116), found 8 of
the 28 probes disagreeing with the spec. They were filed as spec gaps #132
to #138, and #117 changed the spec to what ANEMOS was shown to do. #147 then
changed the probes' expected values to quote the settled text, never to
what ANEMOS printed, and reran them: every probe now agrees. The "Spec gap"
column of the [results](#results) names the gap behind each changed row.

All runs on this page are at bankside commit `2714483`, with ANEMOS at its
pinned commit `f2d4018`, built as in [anemos_build.md](anemos_build.md).

[VER-2]: ../README.md#three-independent-checks

## Contents

- [The command](#the-command)
- [How a probe works](#how-a-probe-works)
- [Results](#results)
- [Waveforms](#waveforms)
- [The check can fail](#the-check-can-fail)
- [What the probes tell #118 and #119](#what-the-probes-tell-118-and-119)
- [Not verified](#not-verified)
- [Requirements](#requirements)

## The command

From the repo root, after `src/top/dv/anemos/fetch_build.sh` (which now also
builds DV's probe testbench, `probe_tb`):

```
python3 -I src/top/dv/anemos/probes/run_probes.py              # every probe, under 2 minutes
python3 -I src/top/dv/anemos/probes/run_probes.py D22 D23      # some
python3 -I src/top/dv/anemos/probes/run_probes.py --break D5   # D5 with wrong expected values
python3 -I src/top/dv/anemos/probes/run_probes.py --list
```

It prints every check (`agree`, `DISAGREE`, or `UNREACHABLE` for a case
the spec describes that can't be made to happen on ANEMOS), what ANEMOS did,
notes, and a summary, and exits 1 if any check disagrees. At `2714483` it exits
0: all 28 probes agree, 115 checks, none unreachable (at `508c54a`, before
#117, 20 of 28 agreed). Each probe's command file, VCD (and FST, if
GTKWave's `vcd2fst` is installed), and ANEMOS's results file are in
`src/top/dv/anemos/sim/run/probes/<probe>/`, which is git-ignored: nothing
from ANEMOS is committed. Only Python's standard library is used.

| File | What it is |
|---|---|
| [probes/run_probes.py](../anemos/probes/run_probes.py) | the probes, one function each, and the command line |
| [probes/probe_lib.py](../anemos/probes/probe_lib.py) | instruction words in ANEMOS's layout; the command stream; one run of ANEMOS; reading the VCD |
| [probes/ctrl_model.py](../anemos/probes/ctrl_model.py) | ANEMOS's control flow (PC, NOP, loop state) as the spec describes it, cycle by cycle: what the control probes compare with |
| [probes/probe_tb.cpp](../anemos/probes/probe_tb.cpp) | DV's testbench for the three probes `pim-cores` can't do: ANEMOS's own `imc_pch` and `pch_driver`, unchanged, with DV's reset control between them (a reset mid-run, or none at all), and a list of the unit's ports |
| [layout.cpp](../anemos/layout.cpp) | #112's layout probe, which now prints every field position, opcode, operand code and file code too |

## How a probe works

Every probe is the same three steps; probe D5 (commands per JUMP fetch)
traced through them:

1. **Stimulus.** The probe writes ANEMOS's command file (`.sci0`) for its
   pseudo-channel simulator `pim-cores`: host writes of register files and
   of the CRF, then PIM commands, one per line, at a cycle. Instruction words
   are written in ANEMOS's layout from the guide's tables (opcodes, operand
   codes, [ANEMOS's layout](../../doc/programmers_guide.md#anemoss-layout)),
   and `probe_lib.layout()` checks every one of those numbers against
   ANEMOS's own headers first. For D5:

   ```
   1  0x100180000 WR 0x3c00...      GRF_A[0] <- 16 x 1.0 (4 DQ cycles)
   5  0x100000000 WR 0x48000000     CRF[0] <- MOV EVEN_BANK, GRF_A[0]
   6  0x100000400 WR 0x10000802     CRF[1] <- JUMP -1, 2
   7  0x100000800 WR 0x20000000     CRF[2] <- EXIT
   12 0x0 WR                        nine PIM commands, cycles 12 to 20,
   ...                              each a WR so a store shows on the bus
   20 0x0 WR
   ```

2. **Run and read.** `pim-cores` runs it and writes a VCD; the probe reads
   each signal at every rising clock edge, with the value just before it
   (what the clocked logic samples). At each command it reads the PC and the
   word the decoder sees, and whether the even bank bus is driven (a store
   executed). For D5: PC = 0, 1, 0, 1, 0, 1, 2, 0, 1; stores at commands 1,
   3, 5, 8.

3. **Check.** The expected values come from the spec only. For the control
   probes they come from `ctrl_model.py`, which applies the guide's ANEMOS
   sentences: each JUMP fetch takes a command ([TOP-ISA-4]), the loop state
   of [TOP-ISA-3], `NOP n` counts *n* cycles ([TOP-ISA-12]), EXIT sets only
   the PC ([TOP-ISA-5]). For D5 it predicts the same PCs and stores, and the
   guide's case A says the program takes 7 commands up to EXIT: 3 MOVs, 3
   JUMP fetches and EXIT. ANEMOS takes 7. All three checks agree.

The data probes read the 16 lanes a store puts on the bank bus, and compare
them with the spec's values. Arithmetic uses exactly representable values,
so every expected result is exact (no rounding to decide). Commands are 5
cycles apart unless the probe is about timing, longer than any ANEMOS write
latency (at most 3, D23), so no probe meets a hazard it isn't about.

## Results

One row per difference row of the two tables, then the "Same in both"
list. "Spec says" is the spec's ANEMOS claim as #117 settled it; "ANEMOS" is
what the probe saw at `2714483`. "Spec gap" names the gap that changed the
row's expected values since `508c54a`, where the row then disagreed.

| Probe | Difference row (rule) | What the probe does | Spec says (ANEMOS) | ANEMOS | Verdict | Spec gap |
|---|---|---|---|---|---|---|
| D1 | Field layout ([guide](../../doc/programmers_guide.md#anemoss-layout)) | the guide's three worked ANEMOS words, encoded and run; bankside's word for `MOV(RELU) GRF_A[3], EVEN_BANK` (0x41001300) run on ANEMOS | R at bit 15, DST# at 14–10; control format identical | the worked words encode as the guide's and do what they say; 0x41001300 writes GRF_A[4] (DST# 4 from bits 14–10) with no ReLU (bit 15 = 0) | agree | |
| D2 | ReLU of −0 and of NaNs with the sign bit set ([TOP-FP-8]) | `MOV(RELU)` from the bank and from GRF_A on 16 inputs, those of "ReLU compared" among them | the "ANEMOS's bank write" column of ReLU compared: negative numbers → 0, negative NaNs pass, −0 reaches the bank as 0x0000 | as said, all 16 lanes, both paths | agree | #132 |
| D3 | `MOV(RELU)` into an SRF or a bank ([TOP-ISA-30]) | the guide's MOV worked cases | R has no effect into SRF_M or the bank; applied into a GRF | as said; GRF → SRF takes lane 0 | agree | |
| D4 | NaN bit patterns; a NaN into MUL, MAD, or an SRF_A operand of ADD ([TOP-FP-6]) | the 7 cases of "NaN results compared", one run each for MUL; a survey of NaN cases | ADD: 0x7FFF, 0xFE00, 0x7E01, 0xFE02, 0xFE02; MUL: no result; the survey table (no result for a NaN into MUL, MAD, or an SRF_A operand of ADD) | as said, 18 checks: the survey's cases, plus ADD and MUL with a NaN bank operand (finishes; no result); a MAC with a NaN accumulator, which the spec doesn't state, finishes with 0x7E00 | agree | #133 |
| D5 | Commands per JUMP fetch ([TOP-ISA-4]) | `MOV; JUMP -1, 2; EXIT`, one command per cycle | 1 command per JUMP fetch; 7 commands up to EXIT (case A) | 7; PC per command as the model | agree | |
| D6 | `NOP n` ([TOP-ISA-12]) | `NOP 3` then a store, a command every cycle and every 2nd cycle; `NOP 0` | *n* cycles from the fetch, commands meanwhile dropped; store on command 4 (every cycle), 3 (every 2nd: case F); `NOP 0` = 256 | 4, 3, and 257 | agree | |
| D7 | JUMP with IMM1 = 0 ([TOP-ISA-13]) | `MOV; JUMP -1, 0; EXIT`, 40 commands | taken; counter wraps to 2³² − 1 | taken 20 times in 40 commands, EXIT never reached (2³² − 1 not run) | agree | |
| D8 | JUMP with IMM0 = 0 or > PC ([TOP-ISA-26]) | `JUMP -0, 3` at PC 1; `JUMP -5, 1` at PC 2, 262 commands | IMM0 = 0: jumps to itself, IMM1 + 1 commands; IMM0 > PC: PC wraps mod 256 into `NOP 0`, then PC 0 | 4 commands at PC 1; PC 253, word 0, the program restarts 256 commands later | agree | |
| D9 | JUMP at a JUMP's target or after a JUMP ([TOP-ISA-27]) | `MOV; JUMP -1, 1; JUMP -2, 1; EXIT` | no extra slot: every JUMP fetch takes one command | PC per command as the model | agree | |
| D10 | Nested loops ([TOP-ISA-28]) | an inner and an outer loop | one loop state, as bankside | as the model | agree | |
| D11 | EXIT and the loop state ([TOP-ISA-5]) | a loop stopped after its first JUMP, then a kernel that is just EXIT, then a fresh `JUMP -1, 1` loop | EXIT sets PC ← 0 only | the fresh loop's body runs 4 times, on the left-over count (bankside: 2) | agree | |
| D12 | Illegal words ([TOP-ISA-2], [TOP-ISA-24]) | reserved opcodes 3, 6, 7, 12–15; the guide's word table; a reserved SRC0 code | reserved opcode: no-op, PC + 1; `MOV GRF_B[0], EVEN_BANK`: no write; `MAC GRF_A[0], ...`: computes, writes nothing; reserved SRC0 into a GRF: written from the host bus | as said; the host bus carries 0, so the GRF entry becomes 0 | agree | |
| D13 | MAD's addend other than SRF_A ([TOP-ISA-23]) | MAD with SRC2 = GRF_B, GRF_A, EVEN_BANK | GRF_A, GRF_B: the addend, indexed by SRC1#; a bank code adds +0 | as said | agree | #134 |
| D14 | MAC's SRC2 as assembled ([TOP-ISA-1], [TOP-ISA-10]) | the same MAC with SRC2 = 0 and 1 | ignored | same result; the words differ in bit 16 only | agree | |
| D15 | MAD with a bank src0 and src1 = GRF_B ([TOP-ISA-19]) | `MAD GRF_B[1], EVEN_BANK, GRF_B[3], SRF_A[3]` alone, before and after an instruction that reads GRF_B through port 2 | GRF_B[0], or the entry the next command's instruction reads through GRF_B's port 2 | GRF_B[0] alone, GRF_B[5] with the next command reading GRF_B[5], GRF_B[0] after an earlier GRF_B[6] read | agree | #135 |
| D16 | FILL ([TOP-ISA-16]) | `FILL GRF_A[0], EVEN_BANK` and `FILL EVEN_BANK, GRF_A[0]` | not implemented | no write, no store, PC + 1 | agree | |
| D17 | Configuration write while running ([TOP-IF-8]) | host SRF writes mid-kernel and inside a `NOP 8`; a host GRF write cut by a PIM command; a host GRF write right after a bank MAC | applied; a PIM command inside a host GRF write's 4 bus cycles cancels it; the host write lands 3 cycles after its command, an instruction's at most 3, so the two never meet | as said | agree | #137 |
| D18 | `err_illegal` and `busy` ([TOP-ISA-2], [TOP-IF-7]) | `probe_tb ports`: the ports of `imc_pch` | none | 11 inputs and the two bank buses; no other output | agree | |
| D19 | Index values 8 to 31 ([guide](../../doc/programmers_guide.md#anemoss-layout)) | MOV with GRF and SRF indices 9, 10, 12 | read 0, writes ignored (read, not run) | as said; not taken mod 8 | agree | |
| D20 | Register files on reset ([TOP-ARCH-5], [TOP-ARCH-9]) | `probe_tb reset-at=k`: GRF_A, GRF_B, SRF_M, SRF_A, CRF written, reset, read back; a control run without the reset | cleared to 0 | all 0, PC 0, CRF[0] 0; the control run keeps the values | agree | |
| D21 | Write-through ([TOP-HAZ-1]) | `ADD GRF_A[0], ...`, then two stores of GRF_A[0] on the next commands | a read in the cycle of the write returns the old value | old value in the write's cycle, the new one a cycle later | agree | |
| D22 | GRF_B read ports ([TOP-ARCH-10]) | MAC GRF_B[1] (register sources, and a bank source), then a port-1 read of GRF_B[2] 1, 2, 3 commands later | the reader 1 command after a MAC with register sources, or 2 after a MAC with a bank operand, and the MAC, both read the ORed index | as said, all 6 cells | agree | #136 |
| D23 | When writes land ([TOP-PIPE-1]) | 7 producers of GRF_A[0], each followed 1 to 4 commands later by `MOV GRF_A[0], SRF_M[1]` | latencies of the timing table (MOV 0; load, ADD, MUL 1; with a bank operand 2; MAD 2, with a bank operand 3); two writes in one cycle become one (case H: 0x0000); case H′: the ADD's 1.25; affected 1 to *L* commands after each producer, up to 3, no margin | as said (out of order below *L*, with a value that is also wrong for a bank-operand producer or a MAD, D26; merged at *L*) | agree | #137 |
| D24 | Bank read after a bank store ([TOP-HAZ-6]) | `MOV EVEN_BANK, GRF_A[0]`, `MOV ODD_BANK, GRF_B[0]` | the store is on the bank bus in its own command's cycle; the read side is outside the unit (not checked) | on the bus in its command's cycle only; `pim-cores` has no bank, its driver supplies every read's data | agree | |
| D25 | State before the first reset ([TOP-IF-13], guide only) | `probe_tb no-reset`: no reset at all, then a kernel | the clocked threads run their reset branch at time 0 | PC 0, CRF[0] decoded, never-written entries 0: no undefined state | agree | |
| D26 | Other shared read ports ([TOP-ARCH-10]) | a MUL or ADD with a bank operand, or a MAD, then a read of the same port on the next command | a late read and the next command's read both get the entry at the ORed index; on the SRF port SRF_A wins | as said: (16, 16), (0, −16), (5, 4) | agree | #138 |
| D27 | −0 ([TOP-FP-5], [TOP-FP-9]) | −0 written by the host, loaded from the bank, made by `MUL` 0 × −1; stored | every −0 lane reaches the bank as +0 (0x0000) | 0x0000 every time | agree | #132 |
| S1 | Same in both: PC wrap ([TOP-ISA-8]) | 31 `NOP 1` and a store at PC 31 | 31 → 0 | as said | agree | |

The rest of the guide's "Same in both" list is covered above: the opcode
and operand codes (checked against ANEMOS's headers before any probe), the
loop state's transitions for IMM1 ≥ 1 (D5, D9, D10), GRF → SRF taking lane 0
(D3), a reserved opcode advancing the PC by one (D12). The rising clock edge
isn't probed on its own: every probe reads ANEMOS at its rising edges.

Each probe's full output (every check, and notes with the cycles, indices
and values seen) is what the command above prints; D4's NaN survey is in
its checks (the one case the spec doesn't state, in a note), D22's table and
D23's 28 cases in its notes.

## Waveforms

The images are GTKWave windows on the probes' VCDs (converted to FST), drawn
from the `.waves.yaml` next to each, at `2714483` (the probes' stimulus didn't
change in #147, and `waves png --check` redraws each image byte for byte
from the new runs): run the probe, then
`.claude/skills/waves/scripts/waves png src/top/dv/doc/img/<name>.waves.yaml`.
ANEMOS's clock period is 3333 ps; each marker is in the middle of the
command's cycle, and the value a check reads is the one just before the
rising edge that ends it.

![D5: every JUMP fetch takes a command](img/anemos_probe_d5_jump.png)

*Figure 1: D5, [TOP-ISA-4], agree. Markers 1 to 7 are the program's seven
commands, each a `WR`: the store (`instr` 48000000) at PC 0 drives
`even_bus` (1, 3, 5), the JUMP (10000802) at PC 1 takes its own command and
sends the PC back to 0 (2, 4), the third JUMP fetch falls through (6), EXIT
(20000000) at PC 2 (7). Source:
[anemos_probe_d5_jump.waves.yaml](img/anemos_probe_d5_jump.waves.yaml), at
`2714483`: `python3 -I src/top/dv/anemos/probes/run_probes.py D5`.*

![D21: no write-through in ANEMOS](img/anemos_probe_d21_write_through.png)

*Figure 2: D21, [TOP-HAZ-1], agree. ADD: `ADD GRF_A[0], GRF_A[1],
GRF_A[1]` (80000021). old: the next command, a store of GRF_A[0]; the ADD's
write is enabled in this cycle (`grfa_wr_en`, index 0), and the store's read
port (`grfa_rd_addr1` = 0) still shows the old 0x4700 (7.0) on lane 0
(`grfa_out1`). new: a cycle later the same read shows 0x4000 (2.0). Source:
[anemos_probe_d21_write_through.waves.yaml](img/anemos_probe_d21_write_through.waves.yaml),
at `2714483`: `python3 -I src/top/dv/anemos/probes/run_probes.py D21`.*

![D22: a bank-source MAC ORs its accumulator index with the read 2 commands later](img/anemos_probe_d22_grfb_port.png)

*Figure 3: D22, [TOP-ARCH-10], agree (settled in #136). MAC: `MAC GRF_B[1],
EVEN_BANK, SRF_M[0]` (B3100400), then `NOP 1`, then a store of GRF_B[2]
(4A400040). 1|2: the store's port-1 index 2 and the MAC's accumulator index 1
meet on `grfb_rd_addr1` = 3, two commands after the MAC, and both read
GRF_B[3] (0x4400, 4.0). acc: the MAC writes GRF_B[1] (`grfb_wr_en`).
store: GRF_B[1] read back, 0x4D00 = 4 + 1 × 16, accumulated onto GRF_B[3]'s
value. The guide says this happens 2 commands after a MAC with a bank
operand (it said one command before #136). Source:
[anemos_probe_d22_grfb_port.waves.yaml](img/anemos_probe_d22_grfb_port.waves.yaml),
at `2714483`: `python3 -I src/top/dv/anemos/probes/run_probes.py D22`
(run `D22_bank_2`).*

![D23: case H on ANEMOS, two writes ORed into one](img/anemos_probe_d23_case_h.png)

*Figure 4: D23 case H, [TOP-PIPE-1], agree (settled in #137). ADD: `ADD GRF_A[0],
GRF_A[1], GRF_A[1]` (80000021). MOV: `MOV GRF_A[0], SRF_M[1]` (40800020) on
the next command; the ADD's write (FPU, select 1) and the MOV's (SRF, select
4) fall in this one cycle, and ANEMOS makes one write with the select ORed,
`grfa_wr_from` = 5, the even bank's bus, which no one drives. store: GRF_A[0]
read back is 0x0000 (`grfa_out1`), as case H now says (before #137 the
spec said 1.0, 0x3C00). Source:
[anemos_probe_d23_case_h.waves.yaml](img/anemos_probe_d23_case_h.waves.yaml),
at `2714483`: `python3 -I src/top/dv/anemos/probes/run_probes.py D23` (run
`D23_ADD_1`).*

![D26: the SRF read port shared between a MUL and the next MOV](img/anemos_probe_d26_srf_port.png)

*Figure 5: D26 case 0, [TOP-ARCH-10], agree (a new difference, settled in #138). MUL: `MUL GRF_A[0],
EVEN_BANK, SRF_M[2]` (91100002), which reads SRF_M a cycle after its command.
2|1: the next command, `MOV GRF_A[5], SRF_M[1]` (40801420), reads SRF_M in the
same cycle; `srf_rd_addr` = 3 and `srf_out` = 0x4C00 (16.0, SRF_M[3]) for
both, and the MOV writes GRF_A[5] from the SRF (`grfa_wr_from` 4). wr: the
MUL writes GRF_A[0] (from the FPU, 1) with 1 × 16. Source:
[anemos_probe_d26_srf_port.waves.yaml](img/anemos_probe_d26_srf_port.waves.yaml),
at `2714483`: `python3 -I src/top/dv/anemos/probes/run_probes.py D26` (run
`D26_0`).*

## The check can fail

`--break <probe>` runs the probe with every expected value made wrong on
purpose (an integer's lowest bit flipped, a list's first item changed), and
the probe must then disagree. D5, which agrees above, broken, at `2714483`
(`python3 -I src/top/dv/anemos/probes/run_probes.py --break D5 D5`), exits 1
(the `(spec: ...)` lines under each check are left out here):

```
=== D5  Commands per JUMP fetch: 0 against 1  ([TOP-ISA-4]; pim-cores)   [broken on purpose: --break]
  [DISAGREE] PC at each command
      spec says: [1, 1, 0, 1, 0, 1, 2, 0, 1]
      ANEMOS:    [0, 1, 0, 1, 0, 1, 2, 0, 1]
  [DISAGREE] commands (1-based) whose store executes
      spec says: [0, 3, 5, 8]
      ANEMOS:    [1, 3, 5, 8]
  [DISAGREE] commands for one run of the program, up to EXIT (3 MOVs, 3 JUMP fetches, EXIT)
      spec says: 6
      ANEMOS:    7
```

The checks changed in #147 can fail too. D23, the probe with the most new
checks, broken, at `2714483`
(`python3 -I src/top/dv/anemos/probes/run_probes.py --break D23 D23`), exits
1 with all 6 checks disagreeing (notes and `(spec: ...)` lines left out):

```
=== D23  When writes land: at the instruction's own latency, 0 to 3 cycles after its command  ([TOP-PIPE-1]; pim-cores)   [broken on purpose: --break]
  [DISAGREE] a MOV from a register writes in its own command's cycle (L = 0)
      spec says: [1, 0, 0, 0, 0, 0, 0]
      ANEMOS:    [0, 0, 0, 0, 0, 0, 0]
  [DISAGREE] each producer's write latency L, as the table: load 1, ADD 1, ADD bank 2, MUL 1, MUL bank 2, MAD 2, MAD bank 3
      spec says: [0, 1, 2, 1, 2, 2, 3]
      ANEMOS:    [1, 1, 2, 1, 2, 2, 3]
  [DISAGREE] at d = L both writes fall in one cycle and become one write (one GRF_A write in the MOV's 4 cycles)
      spec says: broken on purpose
      ANEMOS:    {'load': 1, 'ADD': 1, 'ADD bank': 1, 'MUL': 1, 'MUL bank': 1, 'MAD': 1, 'MAD bank': 1}
  [DISAGREE] case H: ADD GRF_A[0], GRF_A[1], GRF_A[1], then MOV GRF_A[0], SRF_M[1] on the next command: one write from the undriven even bank bus, 0x0000
      spec says: 0x0000 (broken on purpose)
      ANEMOS:    0x0000
  [DISAGREE] case H': ADD GRF_A[0], EVEN_BANK, GRF_A[1] (L = 2), then the MOV on the next command: the ADD's write lands last, 1.25
      spec says: 0x3D00 (broken on purpose)
      ANEMOS:    0x3D00
  [DISAGREE] the distances (commands) at which the MOV doesn't end in order: 1 to L for each producer (out of order below L, merged at L), so up to 3 with no margin
      spec says: broken on purpose
      ANEMOS:    {'load': [1], 'ADD': [1], 'ADD bank': [1, 2], 'MUL': [1], 'MUL bank': [1, 2], 'MAD': [1, 2], 'MAD bank': [1, 2, 3]}
```

The first run, at `508c54a`, was itself the checks failing on real
differences: the eight probes that disagreed there would have passed had
ANEMOS done what the spec then said, and their expected values were changed
only after #117 changed the spec.

## What the probes tell #118 and #119

Read from these runs, for DV's harness. #117 settled the spec on them, and
the [VER-2 table](../README.md#anemos-kernel-translation-ver-2) now handles
each (#147); the same notes are posted on #118 and #119.

- **Write latencies** in ANEMOS, in cycles after the command: MOV from a
  register 0; bank load 1; ADD, MUL with register sources 1; ADD, MUL with a
  bank operand 2; MAD, MAC with register sources 2; with a bank operand 3. A
  host GRF write lands 3 cycles after its command (4 DQ cycles); host CRF and
  SRF writes in their command's cycle.
- **A PIM command during a host GRF write cancels the write** (D17 c);
  `pch_driver` asserts it doesn't happen, but the assert is compiled out.
  The runner must leave 4 cycles after a GRF write.
- **Kernels to exclude**, all now rows of the VER-2 table: any NaN into a
  MUL, a MAD, or an SRF_A operand of an ADD (no result, #133: the runner
  needs a time limit, and a timeout is an exclusion only when the reference
  model shows such a NaN); two writes to one file in one ANEMOS cycle, or a
  younger write landing first (#137); a read of the same file at another
  index 1 command after an ADD, MUL, MAD or MAC with a bank operand or a MAD
  with register sources, 2 after a MAD with a bank operand (#138). All of
  them follow from the timing table of the theory of operation, which
  [anemos_timing.py](../../doc/examples/anemos_timing.py) models.
- **Masks and comparisons** (#119): the ReLU mask is the lanes whose input
  is 0xFC01 to 0xFFFF; −0 is handled by comparing 0x0000 and 0x8000 as equal
  on bank writes, not by a mask (#132).
- **NaN cases beyond the spec's survey** (D4, at `2714483`): a MUL with a
  NaN bank operand doesn't finish either; an ADD with a NaN bank operand
  and a MAC with a NaN accumulator finish, with 0x7E00. The spec's text
  still calls these unmeasured, and its survey table already claims the
  bank-operand ADD: spec gap #152.
- `pim-cores` has no bank: a read's data comes from the command file. The
  bank distance of [TOP-HAZ-6] can't be measured on it, as the VER-2 table
  already says.

## Not verified

- **Why** ANEMOS loses −0 (#132) and doesn't finish on some NaNs (#133). Both
  are consistent with its values being SystemC signals of the `half` type,
  whose IEEE `==` makes −0 equal +0 (a write of −0 over +0 is no change) and
  a NaN unequal to itself (a NaN in a combinational path always looks
  changed). Not checked.
- "Doesn't finish" is a 10 s time limit per run (normal runs take well under
  a second); one run was left for 3 minutes and didn't finish either. Not a
  proof that it never would.
- One ANEMOS configuration: its default `defs.h` (one core per
  pseudo-channel, 64-bit DQ, `MULT_STAGES` = `ADD_STAGES` = 1), built with
  C++17 ([anemos_build.md](anemos_build.md)). The latencies and windows
  depend on it.
- D7 runs 40 commands, not 2³² − 1 jumps. D26 measures distance 1 (and D23
  distance 2 after a bank MAD); other distances and every operand position
  weren't swept. Two arithmetic writes meeting in one cycle (for example a
  MAD, then an ADD to the same file one command later) aren't probed; the
  VER-2 table excludes them on the timing table's prediction alone.
- D4 runs each NaN case once, with the NaN in all 16 lanes and in one
  operand position; NaN cases outside its survey weren't run.
- D17's "the OR can't happen" holds for ANEMOS's command interface
  (`pch_driver` and the interface unit); a testbench that drives the decoder
  directly could still make a host write and an instruction write meet.
- D25 shows that ANEMOS has no undefined state without a reset; it can't
  tell a reset branch run at time 0 from the constructors' initial values,
  which are also 0.
- `probe_tb` is DV's code around ANEMOS's unchanged `imc_pch` and
  `pch_driver`; D18, D20 and D25 run on it, the other probes on ANEMOS's own
  `pim-cores`.

## Requirements

The probes check the spec's statements about ANEMOS, not bankside's RTL
(there is none for `top` yet). The rules whose ANEMOS sentences they check
are in the results table: [TOP-FP-5], [TOP-FP-6], [TOP-FP-8], [TOP-FP-9],
[TOP-ISA-1], [TOP-ISA-2], [TOP-ISA-4], [TOP-ISA-5], [TOP-ISA-8],
[TOP-ISA-10], [TOP-ISA-12], [TOP-ISA-13], [TOP-ISA-16], [TOP-ISA-19],
[TOP-ISA-23], [TOP-ISA-24], [TOP-ISA-26], [TOP-ISA-27], [TOP-ISA-28],
[TOP-ISA-30], [TOP-ARCH-5], [TOP-ARCH-9], [TOP-ARCH-10], [TOP-HAZ-1],
[TOP-HAZ-6], [TOP-PIPE-1], [TOP-IF-7], [TOP-IF-8], [TOP-IF-13]. They are
[VER-2]'s groundwork: #118 and #119 build the comparison on what they found.
