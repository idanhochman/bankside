# VER-2 on directed kernels: lane masks, and the model against ANEMOS

Owner: DV. Task #119. This page shows four things. The reference model
carries the per-lane masks of [VER-2]. A translated kernel runs on the model
and on ANEMOS, and their bank writes are compared lane by lane. The directed
kernels agree everywhere except the marked lanes, and the exclusions are
counted. The tests catch faults put into the code and into their own
expected values on purpose.

The rules come from the system testplan's
[ANEMOS kernel translation (VER-2)](../README.md#anemos-kernel-translation-ver-2)
(the intended-differences table and the masks paragraph under it) and the
unit testplan's
[Masks and the comparison](../unit_testplan.md#masks-and-the-comparison).
The code was written from the spec only. ANEMOS is run, never read. In M3
the model, not the RTL, is compared with ANEMOS (#108), so this page has no
RTL waveform. Its one waveform is ANEMOS running the toy kernel.

Code and tests at commit `5c8adcc`; `f24ca00` changes only the summary
`test_vs_anemos.py` prints. Each result below names its commit.

[VER-2]: ../README.md#three-independent-checks

## What the code does

| File | What it does |
|---|---|
| [env/masks.py](../env/masks.py) | the mark rules: where `MOV(RELU)` sets a mark, and how marks travel through MOV, ADD, MUL, MAD and MAC |
| [env/model.py](../env/model.py), [env/bank.py](../env/bank.py), [env/harness.py](../env/harness.py) | `Model(masks=True)`: every register-file entry carries its marks (16 bits for a GRF, 1 bit for an SRF). They are read in S2 and S4 like the values, write-through included. `rf_write.mask`, `bank_wr.mask` and `OperandRead.marks` carry them out. The v1 bank keeps a column's marks with its data, and the harness passes them back in with the bank data (`step(cin, bank_rd_mask=...)`) |
| [env/compare.py](../env/compare.py) | `run_model(tr)`: the translated kernel's bankside stream on the cycle-level model. `compare(model, anemos)`: the bank writes compared in order, lane by lane. `nan_check(tr)`: the NaN verdict the runner asks for when ANEMOS times out. `vs_anemos(tr)`: all of these for one kernel |
| [unit/anemos_kernels.py](../unit/anemos_kernels.py) | 45 directed kernels in five groups, data from the seed, and the expected marks of the masked ones, derived from the data by the VER-2 rows |
| [unit/test_masks.py](../unit/test_masks.py) | 7 tests, 20 cases, plain pytest, in CI |
| [unit/test_vs_anemos.py](../unit/test_vs_anemos.py) | 6 tests, 46 cases, marker `anemos`. They need the local ANEMOS build and skip themselves without it, so CI runs none of them |
| [unit/test_translate.py](../unit/test_translate.py) | #118's tests. `test_tr_nop_insertion` and `test_tr_preserves_meaning` now also run the model (below) |
| [doc/vs_anemos_toy.py](vs_anemos_toy.py), [doc/vs_anemos_faults.py](vs_anemos_faults.py) | this page's toy example, and the faults |

**The marks.** A mark says "ANEMOS may hold another value in this lane, by
an intended difference". Only `MOV(RELU)` sets one, by two rows of the
VER-2 table:

| `MOV(RELU)` into | Marks the lanes whose input is | Row |
|---|---|---|
| a GRF (from a GRF, the bank, or an SRF broadcast) | 0xFC01 to 0xFFFF, the NaNs with the sign bit set (1023 patterns). Not 0x8000: ANEMOS's model writes every −0 lane to the bank as +0, so the comparison handles −0 (#147) | [TOP-FP-8] |
| an SRF (from a GRF: lane 0) or a bank | sign bit set | [TOP-ISA-30] (ANEMOS ignores R there) |

A mark then travels with the value. A lane-wise operation (ADD, MUL, MAD,
MAC, MAC's accumulator included) ORs its operands' marks. GRF → SRF takes
lane 0's mark. An SRF broadcast of a marked entry marks all 16 lanes. A
bank store keeps the marks with the column, and a load brings them back. A
write of an unmarked value clears them, and so do a configuration write
and a preload. The marks never change a value (`test_masks_off`).

**The comparison.** The bank writes are an ordered sequence of (bank, row,
column, 16 lanes). A different count or another address is a mismatch.
Lane by lane: a marked lane is skipped and counted, and so is whether it
differs. Two NaNs are equal ([TOP-FP-6], NaN as a class). 0x0000 and 0x8000
are equal ([TOP-FP-5]; ANEMOS's model writes −0 as +0, probes D2 and D27).
Any other difference is a mismatch that names the write, the lane and both
values.

**The NaN verdict.** ANEMOS's model doesn't finish some runs that hold a
NaN, so the runner's time limit ends them. A time-out is an exclusion
(`nan-timeout`) only when the model shows one of these cases. Any other
time-out is a failure:

| Case | Source |
|---|---|
| a NaN into any MUL or MAD operand, MAD's SRF_A addend included | probe D4 |
| a NaN read from an SRF, by any instruction (ADD's SRF_A operand, a MOV) | D4 (ADD); this task's runs (MOV), [#165](https://github.com/idanhochman/bankside/issues/165) |
| SRF_M[0] holding a NaN, read or not | this task's runs, #165 |
| a marked lane in one of those places | **[bankside]**: ANEMOS's value there may be a NaN that the model doesn't have (decision 3) |

## 1. Toy example

One kernel, traced from the stimulus through the model and ANEMOS to the
check. Printed by `.venv/bin/python src/top/dv/doc/vs_anemos_toy.py` at
`5c8adcc`. The kernel loads a column through `MOV(RELU)`, adds GRF_A[1],
and stores the sum and GRF_A[1]. Its lanes are chosen so that lane 0 of
the column is a negative NaN, which the mark is for; lane 2 is a signalling
NaN; and lane 3 of GRF_A[1] is −0.

```
1. The kernel (ANEMOS's layout, the probes' encoder) and its data, lanes 0 to 4

   PC 0  0x41008000  MOV(RELU) GRF_A[0], EVEN_BANK
   PC 1  0x00000800  NOP 1
   PC 2  0x82000001  ADD GRF_B[0], GRF_A[0], GRF_A[1]
   PC 3  0x00000800  NOP 1
   PC 4  0x4A400000  MOV ODD_BANK, GRF_B[0]
   PC 5  0x48000020  MOV EVEN_BANK, GRF_A[1]
   PC 6  0x20000000  EXIT

   EVEN_BANK row 100 col 7: 0xFE00 0xBC00 0x7C01 0x3C00 0x3C00 ...
   GRF_A[1]:                0x4000 0x4000 0x3C00 0x8000 0x3800 ...

2. Translated: no exclusion; NOPs inserted for [TOP-HAZ-3]

   PC 0  0x41001000  MOV(RELU) GRF_A[0], EVEN_BANK        kernel PC 0
   PC 1  0x00000800  NOP 1                                kernel PC 1
   PC 2  0x00000800  NOP 1                                inserted
   PC 3  0x82000001  ADD GRF_B[0], GRF_A[0], GRF_A[1]     kernel PC 2
   PC 4  0x00000800  NOP 1                                kernel PC 3
   PC 5  0x00000800  NOP 1                                inserted
   PC 6  0x4A400000  MOV ODD_BANK, GRF_B[0]               kernel PC 4
   PC 7  0x48000010  MOV EVEN_BANK, GRF_A[1]              kernel PC 5
   PC 8  0x20000000  EXIT                                 kernel PC 6

3. The model, masks on (compare.run_model): each write with its lane marks

   S5 write GRF_A[0]: 0x0000 0x0000 0x7C01 0x3C00 0x3C00 ...  marks 0x0001
   S5 write GRF_B[0]: 0x4000 0x4000 0x7E00 0x3C00 0x3E00 ...  marks 0x0001
   S5 store bank 1 row 33 col 3: 0x4000 0x4000 0x7E00 0x3C00 0x3E00 ...  marks 0x0001
   S5 store bank 0 row 44 col 4: 0x4000 0x4000 0x3C00 0x8000 0x3800 ...  marks 0x0000
   reports: none

4. ANEMOS (anemos_runner.run, the local build)

   store bank 1 row 33 col 3: 0xFE00 0x4000 0x7E01 0x3C00 0x3E00 ...  (cycle 96)
   store bank 0 row 44 col 4: 0x4000 0x4000 0x3C00 0x0000 0x3800 ...  (cycle 97)

5. The comparison, lane by lane (compare.compare)

   write lane  model   ANEMOS  verdict
       0    0  0x4000  0xFE00  marked: skipped, counted (they differ)
       0    1  0x4000  0x4000  equal
       0    2  0x7E00  0x7E01  equal as NaNs ([TOP-FP-6])
       0    3  0x3C00  0x3C00  equal
       0    4  0x3E00  0x3E00  equal
       0  5-15 equal
       1    0  0x4000  0x4000  equal
       1    1  0x4000  0x4000  equal
       1    2  0x3C00  0x3C00  equal
       1    3  0x8000  0x0000  equal as zeros (0x8000 against 0x0000)
       1    4  0x3800  0x3800  equal
       1  5-15 equal

   2 writes, 32 lanes: 1 marked (1 differ), 1 NaN class, 1 zero sign; mismatches: none
   -> agree

   ANEMOS's run: src/top/dv/anemos/sim/run/kernels/vs_toy
```

How to read it:

- **Part 2.** The translator (#118) inserts a NOP slot in front of the ADD
  and one in front of the first store, since bankside needs 3 slots between
  a write and a read of the entry ([TOP-HAZ-3]) and ANEMOS needs 2.
- **Part 3.** `MOV(RELU)` into a GRF marks lane 0 only (marks 0x0001), the
  one lane whose input is in 0xFC01 to 0xFFFF. Lane 1 (−1) is cleared to +0
  by both ReLUs, so it isn't marked. The ADD ORs its operands' marks, so
  GRF_B[0] is marked in lane 0 too, and the store takes the mark to the
  bank write. GRF_A[1] was loaded by the host, so its store has no marks.
  `masks.result_mark` does the work in S4, from the marks read in S2.
- **Part 4.** ANEMOS's ReLU (`value < 0`) passes the negative NaN, and NaN
  + 2 stays a NaN (0xFE00). The signalling NaN 0x7C01 + 1 is 0x7E01 in
  ANEMOS's `half` library and 0x7E00 in bankside ([TOP-FP-6]). ANEMOS's
  model writes the −0 of GRF_A[1] lane 3 to the bank as 0x0000.
- **Part 5.** Lane 0 of write 0 is marked: skipped and counted. It does
  differ (2.0 against a NaN), so the mark was needed. Lane 2 is equal as a
  NaN class, and lane 3 of write 1 as a zero. Without the mark, lane 0
  would be a mismatch: the `mask_ignored` fault in section 3 is that case.

![ANEMOS runs the toy kernel: lane 0 keeps the negative NaN through ReLU and ADD](img/vs_anemos_toy.png)

*Figure 1: the toy kernel on ANEMOS's `pim-cores`, from the runner's own
run. The 16-bit signals carry lane 0 (their values are lane 0 of the
data). load: `MOV(RELU) GRF_A[0], EVEN_BANK` (41008000), an RD command.
ReLU: in the next cycle the column is on `even_bus`, `grfa_relu_en` is 1,
and `even2grfa` carries 0xFE00 into GRF_A[0]: ANEMOS's ReLU keeps the
negative NaN, where bankside's makes +0 (the marked lane). ADD: `ADD
GRF_B[0], GRF_A[0], GRF_A[1]` (82000001) reads 0xFE00 and 0x4000
(`grfa_out1`, `grfa_out2`). A cycle later `fpu_out` is 0xFE00, and
`grfb_wr_en` writes it. store 0: `MOV ODD_BANK, GRF_B[0]` (4A400000), a WR
command; `odd2grfb` (lane 0 of the odd bus) is 0xFE00, the value the
runner reads and the comparison skips. store 1: `MOV EVEN_BANK, GRF_A[1]`;
lane 0 of the even bus is 0x4000. The check is made after the run, on the
two stores. Source: [vs_anemos_toy.waves.yaml](img/vs_anemos_toy.waves.yaml),
at `5c8adcc`: `.venv/bin/python src/top/dv/doc/vs_anemos_toy.py`.*

## 2. Results

### The comparison: the directed kernels on ANEMOS

`test_vs_anemos.py` at seed 1, at `f24ca00`, with its summary printed:
`.venv/bin/python -m pytest src/top/dv/unit/test_vs_anemos.py --seed 1 -s`
(46 passed in 32.0 s).

```
VER-2 directed kernels: 45 given, 37 translated and run, 31 agree, 14 excluded
bank writes compared: 70; marked lanes: 102 (of them 97 differ); lanes equal as NaNs only: 57; as zeros only (0x0000 against 0x8000): 80
per kernel:
  mov_grf_grf          instr    agree          4 writes, 0 marked (0 differ), 0 NaN, 4 zero
  mov_grf_srf          instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 0 zero
  mov_srf_srf          instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 32 zero
  mov_bank             instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 3 zero
  add_reg              instr    agree          2 writes, 0 marked (0 differ), 8 NaN, 0 zero
  add_bank             instr    agree          2 writes, 0 marked (0 differ), 10 NaN, 0 zero
  add_srf              instr    agree          1 writes, 0 marked (0 differ), 2 NaN, 0 zero
  mul_reg              instr    agree          1 writes, 0 marked (0 differ), 0 NaN, 2 zero
  mul_bank_srf         instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 6 zero
  mad_reg              instr    agree          1 writes, 0 marked (0 differ), 0 NaN, 0 zero
  mad_bank             instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 0 zero
  mac_reg              instr    agree          1 writes, 0 marked (0 differ), 0 NaN, 0 zero
  mac_bank             instr    agree          1 writes, 0 marked (0 differ), 0 NaN, 0 zero
  nop                  instr    agree          3 writes, 0 marked (0 differ), 0 NaN, 0 zero
  jump                 instr    agree          8 writes, 0 marked (0 differ), 0 NaN, 0 zero
  exit_                instr    agree          1 writes, 0 marked (0 differ), 0 NaN, 0 zero
  neg_zero             instr    agree          2 writes, 0 marked (0 differ), 0 NaN, 24 zero
  inf_nan_add          instr    agree          1 writes, 0 marked (0 differ), 15 NaN, 0 zero
  vadd                 vector   agree          5 writes, 0 marked (0 differ), 19 NaN, 0 zero
  vmul                 vector   agree          5 writes, 0 marked (0 differ), 0 NaN, 9 zero
  vrelu                vector   agree          5 writes, 0 marked (0 differ), 0 NaN, 0 zero
  gemv                 vector   agree          1 writes, 0 marked (0 differ), 0 NaN, 0 zero
  scale_bias           vector   agree          4 writes, 0 marked (0 differ), 0 NaN, 0 zero
  relu_grf             masked   agree          3 writes, 8 marked (8 differ), 0 NaN, 0 zero
  relu_srf             masked   agree          2 writes, 16 marked (16 differ), 0 NaN, 0 zero
  relu_bank            masked   agree          1 writes, 9 marked (8 differ), 0 NaN, 0 zero
  mask_add             masked   agree          1 writes, 5 marked (5 differ), 1 NaN, 0 zero
  mask_srf_add         masked   agree          1 writes, 16 marked (16 differ), 0 NaN, 0 zero
  mask_mad_addend      masked   agree          1 writes, 16 marked (16 differ), 0 NaN, 0 zero
  mask_mac_acc         masked   agree          1 writes, 6 marked (6 differ), 2 NaN, 0 zero
  mask_bank_roundtrip  masked   agree          2 writes, 26 marked (22 differ), 0 NaN, 0 zero
  nan_mul              nan      excluded       NaN into MUL at PC 0 (cycle 39): GRF_A[0] lane(s) [13]
  nan_add_srfa         nan      excluded       NaN read from an SRF by ADD at PC 0 (cycle 39): SRF_A[1] lane(s) [0]
  nan_mad_addend       nan      excluded       NaN into MAD at PC 0 (cycle 38): SRF_A[1] lane(s) [0]
  nan_masked_mul       nan      excluded       marked lane into MUL at PC 3 (cycle 45): GRF_A[0], marks 0x80A3
  nan_srf_mov          nan      excluded       NaN read from an SRF by MOV at PC 0 (cycle 38): SRF_A[3] lane(s) [0]
  nan_srfm0            nan      excluded       SRF_M[0] holds a NaN (0xFE00, written by the host)
  x_fill               excluded not translated fill
  x_nop0               excluded not translated nop0
  x_macmac             excluded not translated early-read
  x_mad_late           excluded not translated late-read
  x_mad_bank_grfb      excluded not translated mad-bank-grfb
  x_index              excluded not translated index>7
  x_jump0              excluded not translated jump-imm1-0
  x_shared_port        excluded not translated shared-port
VER-2 kernels: 45 given, 31 kept, 14 excluded
excluded, by reason (a kernel counts once per reason):
      1  index>7           [guide, ANEMOS's layout] an index value above 7
      1  jump-imm1-0       [TOP-ISA-13] a JUMP with IMM1 = 0
      1  nop0              [TOP-ISA-12] NOP 0 (1 slot against 256)
      1  mad-bank-grfb     [TOP-ISA-19] a MAD with a bank src0 and src1 = GRF_B (ANEMOS bug, D15)
      1  fill              [TOP-ISA-16] FILL (not implemented in ANEMOS)
      1  shared-port       [TOP-ARCH-10] a read port shared with an earlier instruction's late read
      1  early-read        [TOP-HAZ-1] a read in or before the cycle an older write to the entry lands
      1  late-read         [TOP-HAZ-1] a read after a younger write to the entry has landed
      6  nan-timeout       [TOP-FP-6] ANEMOS doesn't finish: a NaN into MUL or MAD, read from an SRF, or in SRF_M[0]
  nan_mul:
      nan-timeout (TOP-FP-6): NaN into MUL at PC 0 (cycle 39): GRF_A[0] lane(s) [13]
  nan_add_srfa:
      nan-timeout (TOP-FP-6): NaN read from an SRF by ADD at PC 0 (cycle 39): SRF_A[1] lane(s) [0]
  nan_mad_addend:
      nan-timeout (TOP-FP-6): NaN into MAD at PC 0 (cycle 38): SRF_A[1] lane(s) [0]
  nan_masked_mul:
      nan-timeout (TOP-FP-6): marked lane into MUL at PC 3 (cycle 45): GRF_A[0], marks 0x80A3
  nan_srf_mov:
      nan-timeout (TOP-FP-6): NaN read from an SRF by MOV at PC 0 (cycle 38): SRF_A[3] lane(s) [0]
  nan_srfm0:
      nan-timeout (TOP-FP-6): SRF_M[0] holds a NaN (0xFE00, written by the host)
  x_fill:
      fill (TOP-ISA-16) at PC 0: FILL (not implemented in ANEMOS)
  x_nop0:
      nop0 (TOP-ISA-12) at PC 1: NOP 0 (1 slot against 256)
  x_macmac:
      early-read (TOP-HAZ-1) at PC 1: acc GRF_B[0] read in cycle 3, PC 0's write lands in cycle 3
  x_mad_late:
      late-read (TOP-HAZ-1) at PC 0: addend SRF_A[1] read in cycle 2, the younger PC 1's write landed in cycle 1
  x_mad_bank_grfb:
      mad-bank-grfb (TOP-ISA-19) at PC 0: a MAD with a bank src0 and src1 = GRF_B (ANEMOS bug, D15)
  x_index:
      index>7 (guide, ANEMOS's layout) at PC 0: SRC0# = 9
  x_jump0:
      jump-imm1-0 (TOP-ISA-13) at PC 1: a JUMP with IMM1 = 0
  x_shared_port:
      shared-port (TOP-ARCH-10) at PC 1: cycle 1: src1 SRF_M[2] of PC 0 and src0 SRF_M[1] of PC 1
```

How to read it:

- **45 directed kernels, 31 compared and agreeing, 14 excluded.** 18 are
  one per instruction, 5 are small vector kernels and 8 hit the masked
  differences. All 31 agree with ANEMOS on every unmarked lane: no
  disagreement is left unexplained. The 14 excluded kernels are excluded
  on purpose, to show that each path counts. 8 are refused by the
  translator, each for its reason. 6 hold a NaN that stops ANEMOS. They
  hit the time limit, and the model's verdict names the case, so they
  count as `nan-timeout`.
- **102 marked lanes, 97 of which differ.** The other 5 are the −0 lanes
  that the [TOP-ISA-30] row marks (into an SRF or a bank). They compare
  equal anyway, since ANEMOS's model writes −0 as +0 (see "Not
  verified"). In every masked kernel, the marks are the ones the
  kernel's data give by the VER-2 rows, write by write.
- **57 lanes equal only as NaNs, 80 only as zeros.** These are the lanes
  where the bits differ but the comparison's rules make them equal:
  ANEMOS's `half` NaNs against 0x7E00 ([TOP-FP-6]), and its +0 bank write
  against bankside's −0. `zero_signed` and `nan_bitwise` (section 3) show
  that each of them is needed.

### All the results

| Command (from the repo root) | Result |
|---|---|
| `.venv/bin/python -m pytest src/top/dv/unit --seed 1` (the CI command), with ANEMOS built, at `5c8adcc` | 258 passed in 90.7 s |
| the same without the ANEMOS tests (`-m "not anemos"`, which CI gets by skipping them), at `f24ca00` | 203 passed in 48.0 s here. #119 adds about 0.7 s of it: `test_masks.py` 0.4 s, the model in `test_translate.py` 0.3 s. CI's step time is in the PR |
| `.venv/bin/python -m pytest src/top/dv/unit/test_masks.py --seed N`, N = 1 to 100, at `5c8adcc` | 20 passed at every seed |
| `.venv/bin/python -m pytest src/top/dv/unit/test_masks.py src/top/dv/unit/test_translate.py --seed N`, N = 1 to 100, at `f24011e` (`test_translate.py` unchanged since) | 64 passed at every seed |
| `.venv/bin/python -m pytest src/top/dv/unit/test_vs_anemos.py --seed N`, N = 1 to 20, at `5c8adcc` | 46 passed at every seed, 32 s each (6 runs hit the 5 s limit on purpose) |

A failing test prints its rerun line, `.venv/bin/python -m pytest <test> --seed N`.
The seed draws each kernel's data and addresses, and the random kernels of
`test_masks_off` and `test_translate.py`.

**The model's parts of #118's tests.** `test_tr_nop_insertion` now runs
every translated kernel's stream on the cycle-level model, which must
report nothing; and with one inserted NOP slot taken out, it must report
[TOP-HAZ-3] or [TOP-HAZ-6]. `test_tr_preserves_meaning` runs the
translated kernel on the cycle-level model, and the kernel's own words, in
the original order without inserted NOPs, on `Model(inorder=True)`, where
every slot sees every earlier result. The bank writes, in order, and every
register entry must be the same. Both pass on 60 random kernels at every
seed above.

## 3. The checks can fail

[vs_anemos_faults.py](vs_anemos_faults.py) puts one fault at a time into
the marks, the model, the bank, the comparison, the NaN verdict, the
stream on the model, or the tests' own expected marks. It edits the source
in memory for one pytest run, so the files on disk are never touched. It
then runs `test_masks.py`, `test_translate.py` and `test_vs_anemos.py` at
seed 1 and lists the tests that fail, with the kernels that caught it.
Run with ANEMOS built, at `5c8adcc`:
`.venv/bin/python src/top/dv/doc/vs_anemos_faults.py` (with no fault: 110 passed in 36.02s).

| Fault | What it breaks | Tests that fail |
|---|---|---|
| `relu_marks_neg_zero` | the ReLU row also marks 0x8000 to 0xFC00 (the -0 lane and every negative number) | `test_anemos_masked` (mask_add, mask_mac_acc, relu_grf); `test_anemos_vectors` (vrelu); `test_mask_relu_input`; `test_mask_travels` |
| `relu_grf_by_sign` | MOV(RELU) into a GRF marks by the sign bit, as into a bank | `test_anemos_masked` (mask_add, mask_mac_acc, relu_grf); `test_anemos_vectors` (vrelu); `test_mask_relu_input`; `test_mask_travels` |
| `relu_srf_unmarked` | MOV(RELU) into an SRF marks nothing ([TOP-ISA-30] row lost) | `test_anemos_masked` (mask_mad_addend, mask_srf_add, relu_srf); `test_mask_relu_srf_bank`; `test_mask_travels` |
| `relu_bank_unmarked` | MOV(RELU) into a bank marks nothing ([TOP-ISA-30] row lost) | `test_anemos_masked` (mask_bank_roundtrip, relu_bank); `test_mask_relu_srf_bank`; `test_mask_travels` |
| `no_lanewise` | ADD, MUL, MAD, MAC results ignore their operands' marks | `test_anemos_masked` (mask_add, mask_bank_roundtrip, mask_mad_addend, mask_srf_add); `test_mask_travels`; `test_masks_off` |
| `no_broadcast` | an SRF mark marks lane 0 only, not all 16 (no broadcast) | `test_anemos_masked` (mask_mad_addend, mask_srf_add, relu_srf); `test_mask_travels` |
| `srf_any_lane` | GRF -> SRF takes a mark from any lane, not lane 0's | `test_mask_travels` |
| `acc_unmarked` | MAC's accumulator mark dropped | `test_anemos_masked` (mask_mac_acc); `test_mask_travels` |
| `bank_forgets` | a bank store doesn't keep the marks with the column | `test_anemos_masked` (mask_bank_roundtrip); `test_mask_travels` |
| `no_clear` | a write of an unmarked value doesn't clear the marks | `test_mask_travels` |
| `marks_change_values` | with masks on, a marked lane's value is zeroed at its write (the marks change a value) | `test_masks_off` |
| `nan_bitwise` | NaNs compared bit for bit, not as a class | `test_anemos_instr` (add_bank, add_reg, add_srf, inf_nan_add); `test_anemos_masked` (mask_add, mask_mac_acc); `test_anemos_vectors` (vadd); `test_compare_nan_class` |
| `zero_signed` | 0x0000 and 0x8000 compared as different | `test_anemos_instr` (mov_bank, mov_grf_grf, mov_srf_srf, mul_bank_srf, mul_reg, neg_zero); `test_anemos_vectors` (vmul); `test_compare_nan_class` |
| `mask_ignored` | marked lanes compared like the others | `test_anemos_masked` (mask_add, mask_bank_roundtrip, mask_mac_acc, mask_mad_addend, mask_srf_add, relu_bank, relu_grf, relu_srf); `test_compare_masked` |
| `mismatch_lost` | an unmarked lane mismatch isn't recorded | `test_compare_masked`; `test_compare_nan_class` |
| `count_unchecked` | a missing bank write isn't a mismatch | `test_compare_masked` |
| `nan_d4_only` | the NaN row as D4 had it: MUL, MAD, ADD's SRF_A only (no MOV from an SRF) | `test_anemos_nan` (nan_srf_mov); `test_anemos_summary`; `test_nan_check` (nan-4) |
| `srfm0_ignored` | SRF_M[0] holding a NaN not a NaN case | `test_anemos_nan` (nan_srfm0); `test_anemos_summary`; `test_nan_check` (nan-5, nan-6) |
| `nan_marks_ignored` | a marked lane into MUL, MAD or an SRF read not a NaN case | `test_anemos_nan` (nan_masked_mul); `test_anemos_summary`; `test_nan_check` (nan-7) |
| `nan_always` | every time-out taken as a NaN exclusion | `test_nan_check` (ok-10, ok-11, ok-12, ok-13, ok-8, ok-9) |
| `stream_lanes_reversed` | run_model loads a GRF entry's lanes in reverse order | `test_anemos_instr` (add_bank, add_reg, add_srf, exit_, jump, mac_bank, mac_reg, mad_bank, mad_reg, mov_grf_grf, mov_grf_srf, mul_bank_srf, mul_reg, nop); `test_anemos_masked` (mask_add, mask_bank_roundtrip, mask_mac_acc, mask_srf_add, relu_bank, relu_grf, relu_srf); `test_tr_preserves_meaning` |
| `stream_no_srf` | bankside's stream drops the SRF loads (only the model sees it) | `test_anemos_instr` (add_srf, mac_bank, mad_bank, mad_reg, mov_srf_srf, mul_bank_srf); `test_anemos_masked` (mask_mac_acc, relu_grf, relu_srf); `test_anemos_nan` (nan_add_srfa, nan_mad_addend, nan_srf_mov, nan_srfm0); `test_anemos_summary`; `test_anemos_vectors` (gemv, scale_bias); `test_nan_check` (nan-2, nan-3, nan-4, nan-5); `test_tr_nop_insertion` |
| `expect_neg_zero` | broken expectation: the masked kernels expect -0 marked | `test_anemos_masked` (mask_add, mask_mac_acc, relu_grf) |

All 24 faults are caught. Every fault in the code is also caught by a test
CI runs (`test_masks.py` or `test_translate.py`); only `expect_neg_zero`,
which breaks `test_vs_anemos.py`'s own expectation, needs ANEMOS. Notes:

- `marks_change_values` went uncaught in the first run: in random kernels a
  marked lane almost always holds the +0 of the ReLU that marked it, so
  zeroing it changed nothing. `test_masks_off` now also runs the directed
  masked kernels on the model, and asserts that some marked lanes hold
  other values. That was a weak test, fixed in `5c8adcc`; the code didn't
  change.
- `stream_no_srf` breaks bankside's stream, not ANEMOS's. Without ANEMOS,
  the model's new part of `test_tr_nop_insertion` catches it (an unwritten
  read; the assembler's checks don't see the loads), and so does
  `test_nan_check`.
- `stream_lanes_reversed` is caught without ANEMOS by
  `test_tr_preserves_meaning`, whose in-order run loads the registers
  through its own code.
- `expect_neg_zero` breaks the expected values, not the code: the masked
  kernels' check of the marks against the VER-2 rows can fail.

## Decisions

Each is **[bankside]**, DV's own.

1. **The marks live in the model** (`Model(masks=True)`), computed in the
   stages where the values are. The other option weighed was a separate
   pass that re-derives the marks from the model's trace of operand reads
   and writes. That would be a second copy of the datapath's routing
   (write-through, the accumulator bypass, SRF broadcast), which is
   exactly where a mark could go astray. With masks off nothing is
   computed, and `test_masks_off` shows the marks never change a value.
2. **The bank's marks come in through a keyword of `step`**
   (`bank_rd_mask`), not a `CycleIn` field. `CycleIn` is the unit's inputs
   as interfaces.md lists them, and the marks are no input of the unit.
   The other option, a `CycleIn` field, would make the RTL testbench's
   input record carry a field with no port.
3. **A marked lane counts as a NaN case in the verdict.** In a marked lane
   the model's value isn't ANEMOS's. After the ReLU row, ANEMOS's value is
   a negative NaN: `nan_masked_mul` puts one into a MUL, and ANEMOS
   doesn't finish. The model there holds +0, so the verdict on values
   alone would call the time-out a failure. The other options weighed:
   - leave the rule as it was and let such runs fail. That would report a
     known difference as a failure;
   - track ANEMOS's own value per marked lane in the model. That is a
     model of ANEMOS inside bankside's model, for one case.

   The cost: a run that hangs for another reason, with a marked lane in
   one of those places, would be taken as a NaN exclusion. The detail
   says "marked lane", so such a kernel is visible in the report.
4. **The NaN verdict takes the cases measured here**: a NaN read from an
   SRF by any instruction, and SRF_M[0] holding a NaN. Two of the first
   directed kernels hung on ANEMOS: `mov_srf_srf` (an SRF holding 0xFE01,
   moved) and `relu_grf` (`MOV(RELU)` from an SRF_M holding a negative
   NaN). The VER-2 row then said any time-out outside the D4 cases is a
   failure. Probing them one at a time (table below) gave the rule. The
   VER-2 row is DV's, so it now names these cases. The spec's survey is
   the architect's, and #165 asks for the rows there. The kernels that hit
   the cases are `nan_srf_mov` and `nan_srfm0`; the instruction kernels no
   longer hold a NaN in an SRF.
5. **The directed kernels' data** come from the seed, by class. ADD and
   MOV get every class, NaNs and infinities of both signs included. MUL,
   MAD and MAC get no NaN and no infinity, since ANEMOS doesn't finish with
   a NaN there (D4). The infinity case of MUL, MAD and MAC is unmeasured
   (0 × Inf makes a NaN inside the multiplier). The masked kernels put
   negative NaNs, −0 and negative numbers in chosen lanes.
6. **Expected marks are derived from the kernel's data** in
   `anemos_kernels.py`, by the VER-2 rows, not by `masks.py`. So
   `test_anemos_masked` checks the marks against the spec's rule, not
   against the code under test. `expect_neg_zero` (section 3) shows that
   this check can fail.

The runs that gave decision 4's rule were made with `anemos_runner.run`
at a 4 s time limit, one run each, ANEMOS `f2d4018` with its default
`defs.h` (scratch scripts, not kept; the two kernels above are the kept
cases):

| Case (NaN 0x7E00 unless noted) | `pim-cores` |
|---|---|
| SRF_M[0] a NaN (also 0xFE00), loaded and never read | doesn't finish |
| `MOV SRF_M[0], GRF_A[1]`, GRF_A[1] all NaNs | doesn't finish |
| `MOV GRF_A[2], SRF_M[0]`, `SRF_M[3]`, `SRF_A[3]` or `SRF_A[0]`, that entry a NaN (also 0xFE01 in SRF_M[0]) | doesn't finish |
| `MOV SRF_A[1], SRF_M[0]`, `MOV SRF_M[2], SRF_A[3]`, the source a NaN | doesn't finish |
| `MOV(RELU) GRF_A[2], SRF_M[0]`, SRF_M[0] = 0xFE01 | doesn't finish |
| SRF_M[3] or SRF_A[0] a NaN, loaded and never read | finishes |
| `MOV SRF_A[0], GRF_A[1]` or `MOV SRF_M[1], GRF_A[1]`, lane 0 a NaN, never read | finishes |
| SRF_M[3] a NaN never read, with an ADD of GRF operands | finishes |
| SRF_M[0] = +Inf, never read | finishes |

## Cross-check: the early and late reads against PR #164's list

PR #164 (#158, open) states in the theory of operation which reads ANEMOS
makes early or late, at the distances bankside allows. Its list was derived
from the timing table (`examples/anemos_timing.py`, section 7). A scratch
script ran the translator's `_analyse_anemos` on two-instruction kernels:
each writer class (MOV from a register, load, ADD/MUL with and without a
bank operand, MAD/MAC with and without one), then each reader role (a
source of each instruction kind, MAD's addend, MAC's accumulator), at 1 to
5 commands apart, both in program order and with the reader older. It
compared the `early-read` and `late-read` exclusions with the list. At
bankside's distances (3 or more commands for an S2 source read; any
distance for the accumulator, which has no rule, [TOP-HAZ-4]; any distance
for the late reads, which are no bankside hazard) the translator excludes
exactly the ten pairs of the list. Below those distances it also excludes
the pairs the table gives, as the VER-2 write-through row says. Examples
are an ADD with register sources and a MOV of its result one command
later, or any source read 1 or 2 commands after a MAD or MAC with a bank
operand. The PR's list doesn't name these, since it lists only bankside's
distances. The PR's text was read only for this check; no test uses it.

## Not verified

- **The model, not the RTL, is compared with ANEMOS.** The RTL joins in M4
  and M5 (#108).
- **The NaN verdict's cases are measured, not explained.** That SRF_M[0]
  hangs ANEMOS even when no instruction reads it is consistent with an
  idle SRF port reading index 0 of SRF_M, but ANEMOS's code wasn't read. A
  NaN held in other SRF entries and only written was run in two cases
  (SRF_M[1], SRF_A[0]), not all.
- **The infinity cases of MUL, MAD and MAC on ANEMOS** are unmeasured; the
  directed kernels avoid them (decision 5).
- **The marks over-mark on purpose in one place.** `MOV(RELU)` into an SRF
  or a bank marks a −0 lane, which then compares equal anyway, as the
  [TOP-ISA-30] row says. `relu_bank`'s counts at seed 1 show it: 9 marked,
  8 of them different.
- **Kernels at scale**: 45 directed kernels, the vector ones over 3 or 4
  columns. GEMV, vector add, multiply and ReLU at scale are M5.
- **One ANEMOS configuration**: its default `defs.h`, at commit `f2d4018`
  ([anemos_build.md](anemos_build.md)).
- **The time limit** is 5 s in the tests, where a run takes well under 1 s.
  That a hung run would never finish isn't proven (as for probe D4).

## Requirements

The unit tests check the DV code's side of these rules, as the
[unit testplan](../unit_testplan.md#requirement-coverage) maps them:
[TOP-FP-5], [TOP-FP-6], [TOP-FP-8], [TOP-ISA-11], [TOP-ISA-29],
[TOP-ISA-30]; and, with the model now in `test_translate.py`, [TOP-HAZ-3],
[TOP-HAZ-6] and [TOP-PIPE-1]. [VER-2] itself, the model against ANEMOS on
the directed kernels, is `test_vs_anemos.py`. None of the rules is checked
on the RTL here.
