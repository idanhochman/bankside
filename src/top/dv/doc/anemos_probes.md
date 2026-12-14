# ANEMOS probes: what ANEMOS really does on each intended difference

Owner: DV. Task #116; the architect's review of the results is #117. The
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
architect (#117 settles them). The probes are not tuned to agree.

All runs on this page are at bankside commit `508c54a`, with ANEMOS at its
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
python3 -I src/top/dv/anemos/probes/run_probes.py              # every probe, about 70 s
python3 -I src/top/dv/anemos/probes/run_probes.py D22 D23      # some
python3 -I src/top/dv/anemos/probes/run_probes.py --break D5   # D5 with wrong expected values
python3 -I src/top/dv/anemos/probes/run_probes.py --list
```

It prints every check (`agree`, `DISAGREE`, or `UNREACHABLE` for a case
the spec describes that can't be made to happen on ANEMOS), what ANEMOS did,
notes, and a summary, and exits 1 if any check disagrees. At `508c54a` it
exits 1: 20 of 28 probes agree. Each probe's command file, VCD (and FST, if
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

One row per difference row of the two tables, in the order of the VER-2
table, then the guide's extra row, two new differences, and the "Same in
both" list. "Spec says" is the spec's ANEMOS claim; "ANEMOS" is what the
probe saw.

| Probe | Difference row (rule) | What the probe does | Spec says (ANEMOS) | ANEMOS | Verdict | Spec gap |
|---|---|---|---|---|---|---|
| D1 | Field layout ([guide](../../doc/programmers_guide.md#anemoss-layout)) | the guide's three worked ANEMOS words, encoded and run; bankside's word for `MOV(RELU) GRF_A[3], EVEN_BANK` (0x41001300) run on ANEMOS | R at bit 15, DST# at 14–10; control format identical | the worked words encode as the guide's and do what they say; 0x41001300 writes GRF_A[4] (DST# 4 from bits 14–10) with no ReLU (bit 15 = 0) | agree | |
| D2 | ReLU of −0 and of NaNs with the sign bit set ([TOP-FP-8]) | `MOV(RELU)` from the bank and from GRF_A on 16 inputs, those of "ReLU compared" among them | −0 passes unchanged (0x8000); negative NaNs pass; negative numbers → 0 | 15 of 16 lanes as said, NaNs included; **−0 comes out 0x0000** (as any −0 does, D27) | **disagree** | #132 |
| D3 | `MOV(RELU)` into an SRF or a bank ([TOP-ISA-30]) | the guide's MOV worked cases | R has no effect into SRF_M or the bank; applied into a GRF | as said; GRF → SRF takes lane 0 | agree | |
| D4 | NaN bit patterns ([TOP-FP-6]) | the 7 cases of "NaN results compared", one run each for MUL; a survey of NaN cases | ADD: 0x7FFF, 0xFE00, 0x7E01, 0xFE02, 0xFE02; MUL: 0x7FFF, 0x7E01 | the 5 ADDs as said; **both MULs: no result, `pim-cores` doesn't finish**; nor does a MAD with a NaN product or addend, or an ADD with a NaN SRF_A operand | **disagree** | #133 |
| D5 | Commands per JUMP fetch ([TOP-ISA-4]) | `MOV; JUMP -1, 2; EXIT`, one command per cycle | 1 command per JUMP fetch; 7 commands up to EXIT (case A) | 7; PC per command as the model | agree | |
| D6 | `NOP n` ([TOP-ISA-12]) | `NOP 3` then a store, a command every cycle and every 2nd cycle; `NOP 0` | *n* cycles from the fetch, commands meanwhile dropped; store on command 4 (every cycle), 3 (every 2nd: case F); `NOP 0` = 256 | 4, 3, and 257 | agree | |
| D7 | JUMP with IMM1 = 0 ([TOP-ISA-13]) | `MOV; JUMP -1, 0; EXIT`, 40 commands | taken; counter wraps to 2³² − 1 | taken 20 times in 40 commands, EXIT never reached (2³² − 1 not run) | agree | |
| D8 | JUMP with IMM0 = 0 or > PC ([TOP-ISA-26]) | `JUMP -0, 3` at PC 1; `JUMP -5, 1` at PC 2, 262 commands | IMM0 = 0: jumps to itself, IMM1 + 1 commands; IMM0 > PC: PC wraps mod 256 into `NOP 0`, then PC 0 | 4 commands at PC 1; PC 253, word 0, the program restarts 256 commands later | agree | |
| D9 | JUMP at a JUMP's target or after a JUMP ([TOP-ISA-27]) | `MOV; JUMP -1, 1; JUMP -2, 1; EXIT` | no extra slot: every JUMP fetch takes one command | PC per command as the model | agree | |
| D10 | Nested loops ([TOP-ISA-28]) | an inner and an outer loop | one loop state, as bankside | as the model | agree | |
| D11 | EXIT and the loop state ([TOP-ISA-5]) | a loop stopped after its first JUMP, then a kernel that is just EXIT, then a fresh `JUMP -1, 1` loop | EXIT sets PC ← 0 only | the fresh loop's body runs 4 times, on the left-over count (bankside: 2) | agree | |
| D12 | Illegal words ([TOP-ISA-2], [TOP-ISA-24]) | reserved opcodes 3, 6, 7, 12–15; the guide's word table; a reserved SRC0 code | reserved opcode: no-op, PC + 1; `MOV GRF_B[0], EVEN_BANK`: no write; `MAC GRF_A[0], ...`: computes, writes nothing; reserved SRC0 into a GRF: written from the host bus | as said; the host bus carries 0, so the GRF entry becomes 0 | agree | |
| D13 | MAD's addend other than SRF_A ([TOP-ISA-23]) | MAD with SRC2 = GRF_B, GRF_A, EVEN_BANK | used as the addend, indexed by SRC1# | GRF_B and GRF_A as said; **EVEN_BANK adds 0** | **disagree** | #134 |
| D14 | MAC's SRC2 as assembled ([TOP-ISA-1], [TOP-ISA-10]) | the same MAC with SRC2 = 0 and 1 | ignored | same result; the words differ in bit 16 only | agree | |
| D15 | MAD with a bank src0 and src1 = GRF_B ([TOP-ISA-19]) | `MAD GRF_B[1], EVEN_BANK, GRF_B[3], SRF_A[3]` alone, before and after an instruction that reads GRF_B through port 2 | reads GRF_B at a stale index | the wrong entry, as said, but **not a stale index**: GRF_B[0], or the *next* instruction's port-2 index | **disagree** | #135 |
| D16 | FILL ([TOP-ISA-16]) | `FILL GRF_A[0], EVEN_BANK` and `FILL EVEN_BANK, GRF_A[0]` | not implemented | no write, no store, PC + 1 | agree | |
| D17 | Configuration write while running ([TOP-IF-8]) | host SRF writes mid-kernel and inside a `NOP 8`; a host GRF write cut by a PIM command; a host GRF write right after a bank MAC | applied; if an S5 write to the same file is in the same cycle, the two are ORed | applied; a host GRF write cut by a command is lost; **the OR can't happen**: a host write and an instruction's write never fall in one cycle | agree; OR unreachable | in #137 |
| D18 | `err_illegal` and `busy` ([TOP-ISA-2], [TOP-IF-7]) | `probe_tb ports`: the ports of `imc_pch` | none | 11 inputs and the two bank buses; no other output | agree | |
| D19 | Index values 8 to 31 ([guide](../../doc/programmers_guide.md#anemoss-layout)) | MOV with GRF and SRF indices 9, 10, 12 | read 0, writes ignored (read, not run) | as said; not taken mod 8 | agree | |
| D20 | Register files on reset ([TOP-ARCH-5], [TOP-ARCH-9]) | `probe_tb reset-at=k`: GRF_A, GRF_B, SRF_M, SRF_A, CRF written, reset, read back; a control run without the reset | cleared to 0 | all 0, PC 0, CRF[0] 0; the control run keeps the values | agree | |
| D21 | Write-through ([TOP-HAZ-1]) | `ADD GRF_A[0], ...`, then two stores of GRF_A[0] on the next commands | a read in the cycle of the write returns the old value | old value in the write's cycle, the new one a cycle later | agree | |
| D22 | GRF_B read ports ([TOP-ARCH-10]) | MAC GRF_B[1] (register sources, and a bank source), then a port-1 read of GRF_B[2] 1, 2, 3 commands later | the instruction issued one cycle after a MAC, and the MAC, read the OR of the indices | as said for the register-source MAC; **for a bank-source MAC it is the instruction issued 2 commands after** | **disagree** | #136 |
| D23 | When MOV and bank stores write ([TOP-PIPE-1]) | 7 producers of GRF_A[0], each followed 1 to 4 commands later by `MOV GRF_A[0], SRF_M[1]` | MOV writes in its decode cycle, loads and arithmetic through the pipeline; case H ends with the ADD's 1.0; within 1 to 3 commands, with one of margin | latencies 0 (MOV) and 1 to 3; out of order below the producer's latency (with a value that is wrong anyway for a bank-operand producer or a MAD, D26); **at the latency both writes are ORed into one** (case H: **0x0000**); affected up to 3 commands, no margin | **disagree** | #137 |
| D24 | Bank read after a bank store ([TOP-HAZ-6]) | `MOV EVEN_BANK, GRF_A[0]`, `MOV ODD_BANK, GRF_B[0]` | the store is on the bank bus in its own command's cycle; the read side is outside the unit (not checked) | on the bus in its command's cycle only; `pim-cores` has no bank, its driver supplies every read's data | agree | |
| D25 | State before the first reset ([TOP-IF-13], guide only) | `probe_tb no-reset`: no reset at all, then a kernel | the clocked threads run their reset branch at time 0 | PC 0, CRF[0] decoded, never-written entries 0: no undefined state | agree | |
| D26 | **New**: shared read ports ([TOP-ARCH-10]) | a MUL or ADD with a bank operand, or a MAD, then a read of the same port on the next command | (not listed: every read is of the instruction's own entry) | **SRF and GRF_A port-1 reads are ORed with the next command's**, like GRF_B's accumulator | **disagree** (new) | #138 |
| D27 | **New**: −0 ([TOP-FP-9], [TOP-FP-5]) | −0 written by the host, loaded from the bank, made by `MUL` 0 × −1; stored | copied (0x8000); a product's sign is the XOR | **0x0000** every time | **disagree** (new) | #132 |
| S1 | Same in both: PC wrap ([TOP-ISA-8]) | 31 `NOP 1` and a store at PC 31 | 31 → 0 | as said | agree | |

The rest of the guide's "Same in both" list is covered above: the opcode
and operand codes (checked against ANEMOS's headers before any probe), the
loop state's transitions for IMM1 ≥ 1 (D5, D9, D10), GRF → SRF taking lane 0
(D3), a reserved opcode advancing the PC by one (D12). The rising clock edge
isn't probed on its own: every probe reads ANEMOS at its rising edges.

Each probe's full output (every check, and notes with the cycles, indices
and values seen) is what the command above prints; D4's NaN survey, D22's
table and D23's 28 cases are in its notes.

## Waveforms

The images are GTKWave windows on the probes' VCDs (converted to FST), drawn
from the `.waves.yaml` next to each, at `508c54a`: run the probe, then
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
`508c54a`: `python3 -I src/top/dv/anemos/probes/run_probes.py D5`.*

![D21: no write-through in ANEMOS](img/anemos_probe_d21_write_through.png)

*Figure 2: D21, [TOP-HAZ-1], agree. ADD: `ADD GRF_A[0], GRF_A[1],
GRF_A[1]` (80000021). old: the next command, a store of GRF_A[0]; the ADD's
write is enabled in this cycle (`grfa_wr_en`, index 0), and the store's read
port (`grfa_rd_addr1` = 0) still shows the old 0x4700 (7.0) on lane 0
(`grfa_out1`). new: a cycle later the same read shows 0x4000 (2.0). Source:
[anemos_probe_d21_write_through.waves.yaml](img/anemos_probe_d21_write_through.waves.yaml),
at `508c54a`: `python3 -I src/top/dv/anemos/probes/run_probes.py D21`.*

![D22: a bank-source MAC ORs its accumulator index with the read 2 commands later](img/anemos_probe_d22_grfb_port.png)

*Figure 3: D22, [TOP-ARCH-10], disagree (#136). MAC: `MAC GRF_B[1],
EVEN_BANK, SRF_M[0]` (B3100400), then `NOP 1`, then a store of GRF_B[2]
(4A400040). 1|2: the store's port-1 index 2 and the MAC's accumulator index 1
meet on `grfb_rd_addr1` = 3, two commands after the MAC, and both read
GRF_B[3] (0x4400, 4.0). acc: the MAC writes GRF_B[1] (`grfb_wr_en`).
store: GRF_B[1] read back, 0x4D00 = 4 + 1 × 16, accumulated onto GRF_B[3]'s
value. The spec says this happens one command after a MAC. Source:
[anemos_probe_d22_grfb_port.waves.yaml](img/anemos_probe_d22_grfb_port.waves.yaml),
at `508c54a`: `python3 -I src/top/dv/anemos/probes/run_probes.py D22`
(run `D22_bank_2`).*

![D23: case H on ANEMOS, two writes ORed into one](img/anemos_probe_d23_case_h.png)

*Figure 4: D23 case H, [TOP-PIPE-1], disagree (#137). ADD: `ADD GRF_A[0],
GRF_A[1], GRF_A[1]` (80000021). MOV: `MOV GRF_A[0], SRF_M[1]` (40800020) on
the next command; the ADD's write (FPU, select 1) and the MOV's (SRF, select
4) fall in this one cycle, and ANEMOS makes one write with the select ORed,
`grfa_wr_from` = 5, the even bank's bus, which no one drives. store: GRF_A[0]
read back is 0x0000 (`grfa_out1`); the spec says 1.0 (0x3C00). Source:
[anemos_probe_d23_case_h.waves.yaml](img/anemos_probe_d23_case_h.waves.yaml),
at `508c54a`: `python3 -I src/top/dv/anemos/probes/run_probes.py D23` (run
`D23_ADD_1`).*

![D26: the SRF read port shared between a MUL and the next MOV](img/anemos_probe_d26_srf_port.png)

*Figure 5: D26 case 0, new difference (#138). MUL: `MUL GRF_A[0],
EVEN_BANK, SRF_M[2]` (91100002), which reads SRF_M a cycle after its command.
2|1: the next command, `MOV GRF_A[5], SRF_M[1]` (40801420), reads SRF_M in the
same cycle; `srf_rd_addr` = 3 and `srf_out` = 0x4C00 (16.0, SRF_M[3]) for
both, and the MOV writes GRF_A[5] from the SRF (`grfa_wr_from` 4). wr: the
MUL writes GRF_A[0] (from the FPU, 1) with 1 × 16. Source:
[anemos_probe_d26_srf_port.waves.yaml](img/anemos_probe_d26_srf_port.waves.yaml),
at `508c54a`: `python3 -I src/top/dv/anemos/probes/run_probes.py D26` (run
`D26_0`).*

## The check can fail

`--break <probe>` runs the probe with every expected value made wrong on
purpose (an integer's lowest bit flipped, a list's first item changed), and
the probe must then disagree. D5, which agrees above, broken, at `508c54a`
(`python3 -I src/top/dv/anemos/probes/run_probes.py --break D5 D5`), exits 1:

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

The eight disagreeing probes of the results are themselves checks failing on
real differences: each disagreement above is a check that would have passed
had ANEMOS done what the spec says.

## What the probes tell #118 and #119

Read from these runs, for DV's harness; the spec's answer comes from #117.

- **Write latencies** in ANEMOS, in cycles after the command: MOV from a
  register 0; bank load 1; ADD, MUL with register sources 1; ADD, MUL with a
  bank operand 2; MAD, MAC with register sources 2; with a bank operand 3. A
  host GRF write lands 3 cycles after its command (4 DQ cycles); host CRF and
  SRF writes in their command's cycle.
- **A PIM command during a host GRF write cancels the write** (D17 c);
  `pch_driver` asserts it doesn't happen, but the assert is compiled out.
  The runner must leave 4 cycles after a GRF write.
- **Kernels to exclude or mask**, beyond the tables: any NaN into a MUL, a
  MAD, or an SRF_A operand of an ADD (no result, #133: the runner needs a
  time limit); a MOV from a register at the producer's latency (#137); a
  read of the SRF or a GRF port 1 one command after a bank-operand ALU
  instruction or a MAD, two after a bank-operand MAD (#138); every −0 lane
  of a bank write (#132).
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
  weren't swept.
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
