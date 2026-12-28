# Worked examples for the top spec

Scripts that check the spec's encoding and worked cases, and their saved
output. Rerun from the repo root after changing `src/top/doc/`; each exits
non-zero if the spec disagrees with itself.

| Script | What it shows | Output | Rerun |
|---|---|---|---|
| [check_isa.py](check_isa.py) | `bankside_isa.yaml` parses; the programmer's guide format, opcode and operand tables match it; the legal-combination counts follow from it; every assembler example assembles, decodes back and is legal, except lines marked `; illegal`, which must be illegal (JUMPs checked at their PC, [TOP-ISA-26]); the [TOP-ISA-10], [TOP-ISA-20], [TOP-ISA-22], [TOP-ISA-23] and [TOP-ISA-26] cases; every MAC assembles with SRC2 = GRF_B ([TOP-ISA-1]) and is legal with any SRC2; every instruction word written in the guide encodes as written; requirement IDs are unique and every reference is defined; every relative link and anchor in the top spec, `src/top/README.md` and DV's `src/top/dv/README.md` resolves (the printed count leaves out DV's file, so the saved output depends only on the architect's files, #163); the ANEMOS layout table matches `src/opcodes.h` as printed in [anemos_ctrl.out](anemos_ctrl.out), and the yaml | [check_isa.out](check_isa.out) | `.venv/bin/python src/top/doc/examples/check_isa.py` |
| [mac_mad_pairs.py](mac_mad_pairs.py) | The options for the MAC/MAD source pairs ([TOP-ISA-22]) and MAD's SRC2 ([TOP-ISA-23]): how Table II's counts follow from the operand sets, the pairs published kernels use, how many two-pair exclusions fit the paper's 14/28, the programs where the options differ, and that the yaml gives the chosen option | [mac_mad_pairs.out](mac_mad_pairs.out) | `.venv/bin/python src/top/doc/examples/mac_mad_pairs.py` |
| [paper_table3.py](paper_table3.py) | Reads Table III's cell borders and labels from the ISCA 2021 PDF, maps each field to its bits and compares with the yaml; prints Table II and the Section III-C sentences on MAC's and MAD's SRC2. Needs your own copy of the paper (not in the repo) and pypdf (in `.venv`, from `requirements-dev.txt`) | [paper_table3.out](paper_table3.out) | `.venv/bin/python src/top/doc/examples/paper_table3.py <paper.pdf>` |
| [loop_trace.py](loop_trace.py) | Slot-level model of the PC, NOP and JUMP loop state ([TOP-ISA-3], [TOP-ISA-5], [TOP-ISA-8], [TOP-ISA-12], [TOP-ISA-13]) next to ANEMOS; the `JUMP -1, 2` trace in the guide is checked against it. The broken-rule cases ([TOP-ISA-26] to [TOP-ISA-28], cases 6 to 9) are checked against the guide's tables, and the ANEMOS model against [anemos_ctrl.out](anemos_ctrl.out) | [loop_trace.out](loop_trace.out) | `.venv/bin/python src/top/doc/examples/loop_trace.py` |
| [jump_rules.py](jump_rules.py) | [TOP-ISA-6] and [TOP-ISA-7] as program-text rules and as run-time checks (#145), on all 41370 programs of one to four words (then EXIT) of MOV, EXIT and `JUMP -a, b` (a = 0 to 3, b = 0 to 2): every run-time report comes from a text break (the first [TOP-ISA-6] report and the [TOP-ISA-7] reports before it pair by pair); a run that resolves the JUMP involved reports the break; the guide's rule for when a [TOP-ISA-7] pair also breaks [TOP-ISA-6]; case 9; and how many programs the options not chosen (a body, a target for a JUMP with IMM1 = 0) would reject with no run-time report, with the guide's worked case | [jump_rules.out](jump_rules.out) | `.venv/bin/python src/top/doc/examples/jump_rules.py` |
| [exit_loop.py](exit_loop.py) | When EXIT can find `loop_active` = 1 ([TOP-ISA-5], #155): with the CRF unchanged, never, on #155's 579194 programs and 30000 random 32-word CRFs (illegal words, NOPs, out-of-range, held-over and nested JUMPs, the wrap), each run followed until its state repeats, with the guide's step-2 invariant checked at every slot; with host CRF writes between triggers, a search over every 4-word CRF and trigger/write sequence (never with writes only at PC 0; two triggers with writes at any PC); and the guide's cases G and H for bankside and option 2, checked against the guide's tables, with the ANEMOS model checked against cases G and H of [anemos_ctrl.out](anemos_ctrl.out) | [exit_loop.out](exit_loop.out) | `.venv/bin/python src/top/doc/examples/exit_loop.py` |
| [anemos_ctrl.cpp](anemos_ctrl.cpp) | A testbench that links ANEMOS's own `src/instr_decoder.cpp`, `src/pc_unit.cpp` and `src/crf.cpp` (commit `f2d4018`, unchanged) and drives one triggering command per cycle (every second cycle in case F). It prints the field positions of ANEMOS's `src/opcodes.h` and three words built from them (read by check_isa.py, group 8), then the PC, decoded word and loop state per cycle for the control cases; cases G and H add host CRF writes between two commands of one kernel and a second kernel ([TOP-ISA-5], read by exit_loop.py). Needs SystemC (2.3.4 was used) | [anemos_ctrl.out](anemos_ctrl.out) | `A=<cnm_framework>; g++ -std=c++17 -I $A/src src/top/doc/examples/anemos_ctrl.cpp $A/src/instr_decoder.cpp $A/src/pc_unit.cpp $A/src/crf.cpp -lsystemc -o <scratch>/anemos_ctrl`, then `SYSTEMC_DISABLE_COPYRIGHT_MESSAGE=1 <scratch>/anemos_ctrl > src/top/doc/examples/anemos_ctrl.out` |
| [fp_relu_nan.py](fp_relu_nan.py) | The ReLU ([TOP-FP-8]) and NaN-result ([TOP-FP-6]) tables in the theory of operation match bit-level models of bankside's rules and ANEMOS's, including the columns of what ANEMOS's model wrote to the bank (probes D2 and D4 of #116); the two ReLU rules differ on exactly 1024 of the 65536 inputs, and on 1023 at ANEMOS's bank, where −0 is +0. Section 5: with a +0 and with a −0 operand, ADD and MUL give equal results, both zeros or both NaN for all 65536 other operands ([TOP-FP-5] against ANEMOS's +0, #132). With `--anemos` it checks the tables against [anemos_fp.out](anemos_fp.out), the output of [anemos_fp.cpp](anemos_fp.cpp) built against ANEMOS's own `src/half.hpp` (commit `f2d4018`, needs SystemC); with `--numpy` it checks the NumPy column on the host and the sign-bit NumPy ReLU on all inputs (needs NumPy, in `.venv`). The saved output is from NumPy 2.5.1 on x86-64 and SystemC 2.3.4 | [fp_relu_nan.out](fp_relu_nan.out) | `.venv/bin/python src/top/doc/examples/fp_relu_nan.py`; full: `g++ -std=c++17 -I <cnm_framework>/src src/top/doc/examples/anemos_fp.cpp -lsystemc -o <scratch>/anemos_fp`, `SYSTEMC_DISABLE_COPYRIGHT_MESSAGE=1 <scratch>/anemos_fp > src/top/doc/examples/anemos_fp.out`, then `.venv/bin/python src/top/doc/examples/fp_relu_nan.py --numpy --anemos src/top/doc/examples/anemos_fp.out` |
| [anemos_nan_survey.out](anemos_nan_survey.out) | The survey of "ANEMOS's model and NaNs" in the theory of operation ([TOP-FP-6]): DV's probe D4 run on ANEMOS `pim-cores` (commit `f2d4018`, default `defs.h`), 18 checks, one run each with 0x7E00 in all 16 lanes; every survey row, including the bank-operand ADD and MUL and the NaN MAC accumulator added in #152, is one of its checks or its note. Saved at bankside `30168f0`. The script is DV's ([anemos_probes.md](../../dv/doc/anemos_probes.md)); this file only keeps its output next to the spec text it backs | [anemos_nan_survey.out](anemos_nan_survey.out) | after `src/top/dv/anemos/fetch_build.sh`: `python3 -I src/top/dv/anemos/probes/run_probes.py D4 > src/top/doc/examples/anemos_nan_survey.out` (about 2 minutes: each run without a result waits 10 s) |
| [anemos_srf_nan.cpp](anemos_srf_nan.cpp) | Why ANEMOS's model doesn't finish with a NaN on its SRF read port ([TOP-FP-6], #165): a testbench that links ANEMOS's own `src/srf.cpp` (commit `f2d4018`, unchanged), wired as `src/imc_core.h` wires it (the read port fed back to the SRF's `srf_in`), and counts the read port's changes in one time step. A NaN on the port (SRF_M[0] with the port idle, or a selected entry) loops in endless delta cycles; a NaN off the port, +Inf, and the port without the feedback don't. Each case runs in its own process. Needs SystemC (2.3.4 was used) | [anemos_srf_nan.out](anemos_srf_nan.out) | `A=src/top/dv/anemos/sim/cnm_framework; g++ -std=c++17 -I $A/src src/top/doc/examples/anemos_srf_nan.cpp $A/src/srf.cpp -lsystemc -o <scratch>/anemos_srf_nan`, then `SYSTEMC_DISABLE_COPYRIGHT_MESSAGE=1 <scratch>/anemos_srf_nan > src/top/doc/examples/anemos_srf_nan.out` |
| [anemos_srf_nan_runs.py](anemos_srf_nan_runs.py) | The SRF NaN cases of #119 and #165 (and D4's ADD with a NaN SRF_A operand) on `pim-cores`, as built and with the SRF loop cut in a scratch copy (`srf::comb_method` writes the port only when its bits change): every NaN-on-the-port kernel doesn't finish as built and finishes patched; the others finish on both with the same stores; D4's MUL with a NaN GRF operand, the control, hangs on both. Uses DV's VER-2 kernel builder and runner as a library. Not run by `spec_check.py`: it builds ANEMOS | [anemos_srf_nan_runs.out](anemos_srf_nan_runs.out) | after `src/top/dv/anemos/fetch_build.sh`: `.venv/bin/python src/top/doc/examples/anemos_srf_nan_runs.py <scratch> > src/top/doc/examples/anemos_srf_nan_runs.out` (about 1 minute) |
| [module_trace.py](module_trace.py) | A toy GEMV program traced cycle by cycle through the v1 module split ([TOP-HIER-2] to [TOP-HIER-5]), with the accumulator bypass done three ways (write-through on the accumulator port, a datapath mux, neither) against an in-order reference; backs the worked case in [hierarchy.md](../hierarchy.md) | [module_trace.out](module_trace.out) | `.venv/bin/python src/top/doc/examples/module_trace.py` |
| [regfile_ports.py](regfile_ports.py) | The read ports each register file needs, counted from the yaml's legal combinations (S2 sources plus the S4 accumulator), against the theory-of-operation table; backs [TOP-ARCH-10] and the `pcu_regfile` instance table ([TOP-HIER-4]) | [regfile_ports.out](regfile_ports.out) | `.venv/bin/python src/top/doc/examples/regfile_ports.py` |
| [hazard_trace.py](hazard_trace.py) | A cycle-level model of register-file reads and writes (S2 sources, the S4 accumulator, S5 writes, triggers and bubbles), with and without write-through: the theory of operation's hazard traces (cases A to D), the distance sweep k = 1 to 4, and 20000 random programs checked against in-order execution ([TOP-HAZ-1], [TOP-HAZ-3], [TOP-HAZ-4]) and every S2 read against [TOP-HAZ-5]. Section 4 adds the v1 bank (S1 request, S5 store, write-first or read-first on the same edge, [TOP-IF-2], [TOP-IF-3]): store then load at the limit (case E), [TOP-HAZ-6] broken with an older store in flight and with a bubble (cases F, G), the bank distance sweep k = 1 to 6, and 20000 random programs with loads and stores checked against in-order execution and every bank read against [TOP-HAZ-7] | [hazard_trace.out](hazard_trace.out) | `.venv/bin/python src/top/doc/examples/hazard_trace.py` |
| [anemos_timing.py](anemos_timing.py) | ANEMOS's read and write timing as the theory of operation states it ("ANEMOS's timing, compared": the per-instruction read and write cycles, a shared read port giving both readers the ORed index, two writes to one file in one cycle merged into one) turned into a cycle model, and run on the programs of the #116 probes: it gives every measured value of D22 (6), D26 (3), D15 (3) and D23 (28), transcribed from `python3 -I src/top/dv/anemos/probes/run_probes.py D15 D22 D23 D26` at `755799a`. Section 6 traces cases H, H′ and I ([TOP-PIPE-1] against ANEMOS's timing). Section 7 (#158) traces the early and late reads (a read sees only the writes landed before its cycle, probe D21) on the 3 programs of #118's `test_runner_read_write_cycles`, against the stores #118 measured on ANEMOS, and lists every such pair at bankside's distances. Doesn't run ANEMOS; standard library only | [anemos_timing.out](anemos_timing.out) | `.venv/bin/python src/top/doc/examples/anemos_timing.py` |
| [hazard_reset.py](hazard_reset.py) | [TOP-HAZ-3] and [TOP-HAZ-6] across a reset (#125): a cycle-level model with triggers, bubbles and reset cycles (the entries in S2 to S4 removed, the one in S5 still writing, [TOP-IF-4]). It traces cases J, K, L and L′ of the theory of operation with what options (a), (b) and (c) report. It also runs 20000 random runs (seed 12), checking every read against [TOP-HAZ-5] and [TOP-HAZ-7] with resets in the run, checking that every run legal under (b) ends as in-order execution of the slots not removed, and counting the runs where the options differ | [hazard_reset.out](hazard_reset.out) | `.venv/bin/python src/top/doc/examples/hazard_reset.py` |
| [cfg_dbg_ports.py](cfg_dbg_ports.py) | The configuration and debug ports over all 8 selects and 32 indices ([TOP-IF-9] to [TOP-IF-12]): the select table in interfaces.md against the yaml, which writes take effect, what each read returns, the out-of-range options, and the debug read in the cycle of a write (write-through or not, with the [TOP-IF-8] gate) | [cfg_dbg_ports.out](cfg_dbg_ports.out) | `.venv/bin/python src/top/doc/examples/cfg_dbg_ports.py` |
| [figures_check.py](figures_check.py) | The figures against the yaml and the models: the three instruction bitfields of the programmer's guide against the yaml's `formats`; in every timing diagram, each instruction's stages at the cycles its trigger gives ([TOP-IF-1], [TOP-PIPE-1]); the accumulator-bypass figure against `hazard_trace.py`'s case D ([TOP-HAZ-2]); `busy` in the busy figure ([TOP-IF-7]); the before-the-first-reset figure against [TOP-IF-13] | [figures_check.out](figures_check.out) | `.venv/bin/python src/top/doc/examples/figures_check.py` |
| [first_reset_rule.py](first_reset_rule.py) | The host's reset-first rule ([TOP-IF-13], item 5, #161): the worked hosts H1 to H4 of interfaces.md cycle by cycle with the verdicts of options (a) and (b); all 32768 host sequences of five cycles, checking that (a) reports exactly the slots and configuration writes with an undefined effect plus the configuration writes with `trig_valid` = 1, that (b) reports all of these, and that every sequence only (b) reports is one neither reports plus triggers in reset cycles, ending in the same state | [first_reset_rule.out](first_reset_rule.out) | `.venv/bin/python src/top/doc/examples/first_reset_rule.py` |
| [spec_check.py](spec_check.py) | The whole suite, below | – | `.venv/bin/python src/top/doc/examples/spec_check.py` |
| [busy_trace.py](busy_trace.py) | A slot-level model of triggers, NOP slots, the loop state, EXIT and reset, with every slot a pipeline entry ([TOP-PIPE-4]): `busy` per [TOP-IF-7] against options (1b) and (2b), cycle by cycle for the worked cases (P, Q, S checked word for word against the tables in interfaces.md; R and T printed), and 5000 random runs checking that (1b) accepts the same configuration writes ([TOP-IF-8]), that no accepted write meets an S5 write ([TOP-HIER-6]), and the falling-edge rule | [busy_trace.out](busy_trace.out) | `.venv/bin/python src/top/doc/examples/busy_trace.py` |

The ANEMOS behaviour in `loop_trace.py` is read from github.com/gem5-X/cnm_framework
at commit `f2d4018` (`src/instr_decoder.cpp`, `src/pc_unit.cpp`, `src/crf.cpp`),
and checked against the run of those files in `anemos_ctrl.out`.

The ANEMOS facts in `mac_mad_pairs.py` and in the MAD section of the guide are
read from the same commit (`src/instr_decoder.cpp`, `inputs/src/map_dp.cpp`,
`inputs/src/map_conv.cpp`), also not run. `paper_table3.out` was produced with
pypdf 6.14.2 from an IEEE Xplore copy of the paper.

The ANEMOS facts behind [TOP-ARCH-5], [TOP-ARCH-10], [TOP-HAZ-1] and
[TOP-IF-9] to [TOP-IF-12] (register files cleared on reset, not
write-through, 0 for a read index above their size, writes to one ignored,
GRF_B's shared port 1, the host select codes) are read from the same commit
(`src/rf_twoport.h`, `src/rf_threeport.h`, `src/instr_decoder.cpp`,
`src/interface_unit.cpp`, `src/opcodes.h`, `src/defs.h`), not run.

The ANEMOS fact behind the counting rule of [TOP-HAZ-3] across a reset (its
reset restarts `clk_thread`, whose first lines clear the write pipelines;
no hazard check anywhere in the decoder) is read from the same commit
(`src/instr_decoder.cpp`), not run.

The ANEMOS facts behind [TOP-ARCH-8] and [TOP-IF-7] (a bank store driven
in its command's cycle, no busy output) are read from the same commit
(`src/instr_decoder.cpp`: `even_out_en`; `src/interface_unit.cpp`), and
were then confirmed by the #116 probes (D24, D18). ANEMOS's read and write
timing behind [TOP-PIPE-1] option (b), [TOP-ARCH-10] option (c) and
[TOP-IF-8], and the −0 and NaN behaviour of its model ([TOP-FP-5],
[TOP-FP-6]), are measured by those probes
([anemos_probes.md](../../dv/doc/anemos_probes.md)), and settled in #117.

The ANEMOS facts behind the SRF NaN rule of [TOP-FP-6]'s survey (#165: the
SRF read port fed back to the SRF's own input, `srf::comb_method` sensitive
to it, half's `operator==` false for a NaN, the decoder's idle SRF select
index 0 of SRF_M) are read from the same commit (`src/imc_core.h`,
`src/srf.cpp`, `src/half.hpp`, `src/instr_decoder.cpp`), shown on ANEMOS's
own SRF by `anemos_srf_nan.cpp`, and confirmed on `pim-cores` by
`anemos_srf_nan_runs.py`.

## The whole suite

[spec_check.py](spec_check.py) runs every check of every module's spec in
one command, from the repo root:

```
.venv/bin/python src/top/doc/examples/spec_check.py
```

1. Every script in `src/*/doc/examples/`, six at a time. Each must exit 0,
   and where the saved `.out` is the output of the script's default command
   (every script but the three below), the new output must equal it byte
   for byte. `--update` rewrites the `.out` files that differ instead; use
   it only when the change is intended, and commit them with the change.
2. `.claude/skills/diagrams/scripts/render.py --check src/`: every SVG
   exists and matches its source.
3. Requirement IDs across all modules: each defined once, in the doc of the
   module whose prefix it carries ([TOP-HIER-1]); every ID referenced is
   defined (VER-n in DV's [testplan](../../dv/README.md)).
4. Every relative link and anchor in `src/*/doc/` and `src/*/README.md`.

It takes about six minutes on six cores (`fadd_check.py` is the longest)
and exits non-zero if anything fails. `paper_table3.py` isn't run: it needs
your own copy of the paper. Nor is `anemos_srf_nan_runs.py`: it builds and runs
ANEMOS.

### The NumPy and ANEMOS runs

Three scripts have a fuller form, and their saved `.out` is from it:

| Script | Full command, from the repo root | Needs | Time |
|---|---|---|---|
| `src/fp16_mul/doc/examples/fmul_check.py` | `<py> src/fp16_mul/doc/examples/fmul_check.py --numpy --exhaustive --anemos src/fp16_mul/doc/examples/anemos_fmul.out` | NumPy | about 15 minutes |
| `src/fp16_add/doc/examples/fadd_check.py` | `<py> src/fp16_add/doc/examples/fadd_check.py --numpy --exhaustive --anemos src/fp16_add/doc/examples/anemos_fadd.out` | NumPy | about 30 minutes |
| `src/top/doc/examples/fp_relu_nan.py` | `<py> src/top/doc/examples/fp_relu_nan.py --numpy --anemos src/top/doc/examples/anemos_fp.out` | NumPy | seconds |

`<py>` is `.venv/bin/python`: `.venv` has NumPy 2.5.1, pinned in
`requirements-dev.txt`. The saved outputs are from CPython 3.12.3 and NumPy
2.5.1 on x86-64. To run the three full commands as well and compare their
output with the saved `.out` files:

```
.venv/bin/python src/top/doc/examples/spec_check.py --full --numpy-python .venv/bin/python
```

`--numpy-python` names the interpreter for the full commands; without it
`spec_check.py` uses `python3` from the `PATH`, which works only if that one
has NumPy too. The ANEMOS halves read the saved ANEMOS outputs
(`anemos_fmul.out`, `anemos_fadd.out`, `anemos_fp.out`); rebuilding those
needs SystemC and an ANEMOS checkout, as each module's doc says. The NaN
column of `fp_relu_nan.py` and the NumPy NaN bits depend on the host's
floating-point unit (x86-64 here).
