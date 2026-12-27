# top/dv: unit testplan for the DV environment

Owner: DV. Readers: everyone, except the designer while writing RTL.

The system testplan ([README.md](README.md)) says what the RTL is checked
against: the bankside reference model ([VER-1]), ANEMOS on translated kernels
([VER-2]) and NumPy ([VER-3]). This plan is for the DV code those checks
stand on, before it is written: the **assembler**, the **reference model**,
the **ANEMOS translator** and host stream, the **lane masks** and the
**ANEMOS runner**. It fixes where the code lives, how its unit tests run, the
model's interface, what "unit-tested against plain NumPy maths" means, and,
for every top-level requirement, the named unit tests that check the code's
side of it, or why there are none.

It is written from the spec alone (`src/top/doc/`, the ISA yaml and the
system testplan), not from RTL (there is none for `top` yet) and not from
Samsung material. ANEMOS's public repo (github.com/gem5-X/cnm_framework,
BSD-3) was read only to plan the runner; the facts taken from it are marked
"read, not run" and are checked when ANEMOS is built (#112).

The tests are written by the tasks that write the code, each to this plan:

| Task | Writes | Tests in |
|---|---|---|
| #113 | the ISA tables and the assembler; the CI pytest step | `test_isa.py`, `test_asm.py`, `test_asm_rules.py` |
| #114 | the model's functional core | `test_model_ops.py`, `test_model_fp.py`, `test_model_control.py`, `test_model_flags.py` |
| #115 | the model's cycle level, the bank model | `test_model_cycle.py`, `test_model_hazards.py`, `test_model_ports.py` |
| #118 | the translator, the host streams, the runner | `test_translate.py`, `test_anemos_runner.py` |
| #119 | the lane masks, the comparison, the model's parts of `test_translate.py` | `test_masks.py`, `test_vs_anemos.py` |
| #116 | ANEMOS probes (their own review page, not unit tests) | `anemos/probes/` |

Every test below has the status **planned** until its task merges it; the
task then changes it to **pass** with the commit and the command.

| Tests | Status |
|---|---|
| `test_isa.py`, `test_asm.py`, `test_asm_rules.py` (#113) | **pass** at `38608d8`: `.venv/bin/python -m pytest src/top/dv/unit --seed 1` ([review page](doc/asm.md)) |
| `test_model_ops.py`, `test_model_fp.py`, `test_model_control.py`, `test_model_flags.py` (#114) | **pass**: `.venv/bin/python -m pytest src/top/dv/unit --seed 1` ([review page](doc/model.md)) |
| `test_model_cycle.py`, `test_model_hazards.py`, `test_model_ports.py` (#115) | **pass**: `.venv/bin/python -m pytest src/top/dv/unit --seed 1` ([review page](doc/model_cycle.md)) |
| `test_translate.py`, `test_anemos_runner.py` (#118) | **pass**: see the [review page](doc/anemos_translate.md) for the commit, the commands and the seeds; the model's parts (#119) pass too ([review page](doc/vs_anemos.md)) |
| `test_masks.py`, `test_vs_anemos.py` (#119) | **pass**: see the [review page](doc/vs_anemos.md) for the commit, the commands and the seeds |
| every other test below | planned |

[VER-1]: README.md#three-independent-checks
[VER-2]: README.md#three-independent-checks
[VER-3]: README.md#three-independent-checks

## Contents

- [Layout](#layout)
- [How the unit tests run](#how-the-unit-tests-run)
- [The ISA tables and the assembler](#the-isa-tables-and-the-assembler)
- [The reference model's interface](#the-reference-models-interface)
- [What "against plain NumPy maths" means](#what-against-plain-numpy-maths-means)
- [Model tests](#model-tests)
- [Translator, streams and runner](#translator-streams-and-runner)
- [Masks and the comparison](#masks-and-the-comparison)
- [Requirement coverage](#requirement-coverage)
- [Decisions](#decisions)
- [Open points](#open-points)

## Layout

```
src/top/dv/
  README.md               the system testplan (VER items)
  unit_testplan.md        this plan
  check_testplan.py
  env/                    DV code; on opendv's Python path for top's cocotb tests (M4)
    isa.py                the ISA yaml as Python tables: fields, codes, legality      #113
    asm.py                assembler, disassembler, programming-rule checks            #113
    fp16_lane.py          the FP16 lane operations of the model ([TOP-FP-*])          #114
    model_core.py         state, written flags, decode, one slot's semantics          #114
    model.py              Model, CycleIn, CycleOut, Report; the cycle level and the
                          in-order stand-in (Model(inorder=True))                     #114, #115
                          the cycle level under the same interface                    #115
    bank.py               the v1 bank: two banks, write first on the same edge        #114, #115
    harness.py            host-side helpers: reset, load, run a stream, drain, read   #114, #115
    anemos_translate.py   ANEMOS words to bankside words, NOP insertion, exclusions   #118
    anemos_stream.py      the ANEMOS and bankside host command streams                #118
    anemos_runner.py      runs a kernel on the local ANEMOS build, returns bank writes #118
    masks.py              the lane marks: where MOV(RELU) sets them, how they travel  #119
    compare.py            a translated kernel on the model; the bank-write
                          comparison (NaN as a class, ±0, masked lanes counted);
                          the NaN verdict for the runner                              #119
  unit/                   plain pytest unit tests of env/ (not opendv)
    pytest.ini            options, markers
    conftest.py           sys.path, --seed, the rerun line on a failure
    np_oracle.py          the NumPy oracle: imports NumPy only, nothing from env/
    model_util.py         test-side helpers: lane packing, FP16 operands, a bench    #114
    model_spec_cases.py   the guide's control-flow tables, read at run time           #114
    spec_cases.py         reads worked cases out of the spec text at run time
    anemos_util.py        the translator and runner tests' kernels and checks         #118
    anemos_kernels.py     the directed VER-2 kernels, with their expected marks       #119
    test_*.py             the tests below
  anemos/                 ANEMOS as an external dependency                            #112
    fetch_build.sh        fetches cnm_framework at the pinned commit, builds it
    probes/               the probes of the intended differences                     #116
    sim/                  the checkout and the build (git-ignored by src/**/sim/)
  tests/                  cocotb tests of the RTL (opendv), from M4
  doc/                    review pages
```

- The yaml is read where it is (`src/top/doc/bankside_isa.yaml`), at import,
  by `isa.py`. No copy and no generated file: the yaml's header says the
  Python decoder and assembler are to come from it, and reading it at import
  is that, with nothing to regenerate. The SystemVerilog package isn't
  DV's and isn't in this plan.
- `src/common/dv/env/` (`fp16_bits.py`, `spec_md.py`) is reused: the bit
  classes and the NaN rule, and reading tables out of the spec.
- Nothing from ANEMOS is committed: the checkout lives under
  `src/top/dv/anemos/sim/`, which the existing `src/**/sim/` line of
  `.gitignore` already ignores.

## How the unit tests run

**Plain pytest, not opendv** (the maintainer's decision, #108). They test
Python code, not RTL, so they have no toplevel, no opendv target and no
`sanity` suite. From the repo root:

```
.venv/bin/python -m pytest src/top/dv/unit                 # random seed, printed in the header
.venv/bin/python -m pytest src/top/dv/unit --seed 1        # the CI command
.venv/bin/python -m pytest src/top/dv/unit/test_asm.py::test_asm_errors --seed 1234
```

- **One command everywhere.** CI runs the second line. The tests that need
  ANEMOS carry the `anemos` marker and skip themselves, with the reason
  printed, when the ANEMOS build in `src/top/dv/anemos/sim/` is missing; so
  the same command runs everything locally and everything else in CI.
- **pytest needs to be in `requirements-dev.txt`.** It isn't today, and
  neither `.venv` nor the system Python has it. The file is the user's;
  #113 can't add its CI step until it holds a pinned `pytest`. Everything
  else the tests import is there already (NumPy 2.5.1, PyYAML 6.0.3).
- **Configuration** sits in `src/top/dv/unit/pytest.ini`, so pytest takes
  that folder as its root, and `conftest.py` there is loaded first:
  - `-p no:cacheprovider`, so no `.pytest_cache/` appears in the tree;
  - markers: `anemos` (needs the ANEMOS build);
  - `conftest.py` puts `src/top/dv/env/` and `src/common/dv/env/` on
    `sys.path`, as opendv's `dv.pythonpath` does for the cocotb tests.
- **Seeds.** `--seed N` (default: a random seed, printed in the session
  header). Each test draws from its own generator, seeded with the seed and
  the test's node id, so selecting tests with `-k` or reordering them
  doesn't change any test's values. A failing test prints its rerun line,
  `.venv/bin/python -m pytest <nodeid> --seed N`. No test seeds itself from
  the clock.
- **Budget.** The whole CI run (everything but `anemos`) stays under 60 s on
  a GitHub runner, so it costs little of CI's 5 to 10 minutes (#108). The
  exhaustive sets below are sized for that: the largest, all 65536 bit
  patterns through ReLU and through every copy path, is about 4096
  vector instructions per path on the model.
- **Failures are findings.** A failure in a unit test is a bug in DV's own
  code, so it is fixed in the same task with the PR saying so; a failure
  that shows the spec is unclear is filed as a spec gap.

## The ISA tables and the assembler

Task #113. The assembler is DV's tool for writing stimulus; its tests check
it against the yaml and the programmer's guide, never against itself.

### What the assembler does

- **Syntax** of the [programmer's guide](../doc/programmers_guide.md#assembler-syntax):
  one instruction per line, operands in the order DST, SRC0, SRC1 (, SRC2),
  comma separated; `;` starts a comment; a bank operand has no index;
  `MOV(RELU)` is one token.
- **Encoding** from the yaml ([TOP-ISA-1]): every unused bit 0, every field
  the instruction ignores 0, except MAC's SRC2, written as GRF_B (1); the
  index field of a bank operand 0 ([TOP-ISA-9]) except MAD's SRC1#, which
  holds the addend index ([TOP-ISA-20]); SRC2 of ADD and MUL 0
  ([TOP-ISA-10]); MAD's SRC2 the SRF_A code (3) ([TOP-ISA-23]); R of FILL 0;
  IMM1 of NOP and both IMMs of EXIT 0 ([TOP-ISA-25]).
- **MAD's index rule** ([TOP-ISA-20]): with a GRF or SRF_M src1, the SRF_A
  index must equal src1's (`MAD d, a, SRF_M[2], SRF_A[3]` is rejected); with
  a bank src1, SRC1# is the SRF_A index alone.
- **Errors**, each with the line number and the rule: a line that doesn't
  parse; an unknown mnemonic or operand name; an index outside 0 to 7, an
  index on a bank or none on a register; an immediate outside its field
  (NOP IMM0 0 to 255, JUMP IMM0 0 to 255 and IMM1 0 to 2047); every illegal
  class of [TOP-ISA-2] (reserved codes can't be named, so: a combination
  outside the `legal` lists, MAD's SRC2 other than SRF_A, a JUMP outside
  [TOP-ISA-14] at its PC); `FILL(RELU)` and `(RELU)` on anything but MOV; a
  program longer than the CRF's 32 entries.
- **Programming rules it can see** in the program text
  ([programming rules](../doc/programmers_guide.md#programming-rules)):
  [TOP-HAZ-3] (counted in slots along every path of one run from PC 0: `NOP
  n` is *n* slots, `NOP 0` one, a JUMP none, the loop's back edge when IMM1
  ≥ 1, the fall-through, and the PC wrap from 31 to 0), with the MAC
  accumulator exempt ([TOP-HAZ-4]); [TOP-ISA-6]; [TOP-ISA-7]; [TOP-ISA-14].
  [TOP-HAZ-6] and [TOP-IF-6] depend on the host and are the model's to
  report. As built (#113): [TOP-ISA-6] and [TOP-ISA-7] are checked on the
  program text, and [TOP-HAZ-3] along the run. The run follows the control
  flow slot by slot, which covers every path, because the control flow
  doesn't depend on data. [TOP-ISA-6] and [TOP-ISA-7] follow the
  program-text rules of the guide's
  [JUMP rules: the text and the run](../doc/programmers_guide.md#jump-rules-the-text-and-the-run)
  (#145, #150): only a JUMP that keeps [TOP-ISA-14] and has IMM1 ≥ 1 has a
  target and a body; an illegal JUMP has neither and no word "after" it
  (it is reported under [TOP-ISA-14] only); a JUMP word reached from a legal
  JUMP counts for [TOP-ISA-7] whether it is legal or not.
- **For tests that need what the spec forbids** (VER-8, VER-10, VER-12):
  `allow=` waives named checks (`illegal`, `HAZ-3`, `ISA-6`, `ISA-7`,
  `ISA-14`) one by one; a `.word 0x...` line places a raw word; and
  `encode(mnemonic, fields)` builds a word from named field values,
  ignored fields included. A waived check still returns its finding, so a
  test can assert which rules its program breaks.
- **Disassembler**: word (and PC, for JUMP's legality) to text in the
  assembler's own form, with a note for each illegal or ignored field that
  isn't zero.

### `test_isa.py`: the tables against the yaml

| Test | What it checks | IDs |
|---|---|---|
| `test_isa_formats` | every field's bit range is the yaml's, read by the test itself; the unused bits of each format are exactly the complement | [TOP-ISA-1] |
| `test_isa_codes` | opcodes and operand codes against the yaml and the guide's table (read from the text); 3, 6, 7, 12 to 15 reserved opcodes, 6 and 7 reserved operand codes | [TOP-ISA-2] |
| `test_legal_counts` | ADD 40, MUL 32, MAC 16, MAD 32, MOV 20 (× R), FILL 4, the counts the spec states | [TOP-ISA-22], [TOP-ARCH-7] |
| `test_legality_exhaustive` | every opcode × DST × SRC0 × SRC1 × SRC2 × A (16 × 8⁴ × 2 = 131072 words) is legal exactly when a second evaluator, written in the test from the yaml's `legal`, `constraints` and `v1_illegal` and the prose of [TOP-ISA-10] and [TOP-ISA-23], says so; random values in every ignored field never change the verdict | [TOP-ISA-2], [TOP-ISA-10], [TOP-ISA-23], [TOP-ARCH-1], [TOP-ARCH-7] |
| `test_jump_legality_by_pc` | every PC 0 to 31 × IMM0 0 to 255: illegal exactly when IMM0 = 0 or IMM0 > PC; every JUMP at PC 0 illegal | [TOP-ISA-14], [TOP-ISA-26] |
| `test_control_ignored_fields` | NOP with any IMM1, EXIT with any IMM0 and IMM1, any value in bits 27 to 19 of the control format: legal | [TOP-ISA-25], [TOP-ISA-1] |

### `test_asm.py`: the assembler

| Test | What it checks | IDs |
|---|---|---|
| `test_asm_guide_syntax` | every line of the guide's syntax block assembles (each at a PC where it is legal) | [TOP-ISA-1] |
| `test_asm_guide_words` | every instruction-and-word pair in the guide's tables, read from the text, assembles to that word and disassembles back; the `; illegal` lines and the illegal rows only with `allow=illegal` | [TOP-ISA-1], [TOP-ISA-2], [TOP-ISA-23] |
| `test_asm_zero_fill` | for every legal combination (with R = 0 and 1 for MOV), the word's unused bits, bank index fields, SRC2 (0, or 1 for MAC, 3 for MAD), R of FILL and A are as the encoding rules above; checked against the yaml's ranges by the test, not by `isa.py` | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16] |
| `test_asm_mac_src2` | `MAC GRF_B[0], EVEN_BANK, SRF_M[0]` is `0xB3110000`; every MAC has SRC2 = 1 | [TOP-ISA-1], [TOP-ISA-10] |
| `test_asm_mad_index` | the index rule: equal indices accepted, unequal rejected, bank src1 puts *j* in SRC1# (1 to 7) | [TOP-ISA-20] |
| `test_asm_roundtrip` | random legal instructions: text → word → text and word → text → word give back the same | [TOP-ISA-1] |
| `test_asm_errors` | one bad line per error class above, each rejected with its line and rule: crossed bank pairs, two banks, SRF_A twice in ADD, SRF_M in ADD, a MAC into GRF_A, MAD's SRC2 not SRF_A, FILL between registers, `FILL(RELU)`, `ADD(RELU)`, out-of-range indices and immediates, a JUMP outside [TOP-ISA-14], 33 lines | [TOP-ISA-2], [TOP-ISA-14], [TOP-ISA-15], [TOP-ISA-16], [TOP-ISA-17], [TOP-ISA-18], [TOP-ISA-21], [TOP-ISA-23], [TOP-ARCH-7] |
| `test_asm_errors_length` | a program of 32 words accepted, 33 rejected on the 33rd word's line (the 33-line case of `test_asm_errors`, split out because it needs a whole program) | – |
| `test_asm_raw_and_fields` | `.word` and `encode()` place exactly the bits asked for, ignored fields included, and report which fields are non-zero ignored ones | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-25] |

### `test_asm_rules.py`: the programming rules

| Test | What it checks | IDs |
|---|---|---|
| `test_rule_haz3_distance` | producer then consumer *k* = 1 to 4 slots later (`NOP k−1` between): rejected below 3, accepted from 3, for each producer (MOV, FILL and MOV loads, ADD, MUL, MAD, MAC) and each place a source is read (src0, src1, MAD's SRF_A addend, a store's source) | [TOP-HAZ-3] |
| `test_rule_haz4_exempt` | a MAC right after any producer of its GRF_B entry is accepted; a MAC that reads that entry as src0 or src1 is not | [TOP-HAZ-4] |
| `test_rule_haz3_paths` | the slot count along the loop's back edge, the fall-through, a `JUMP` with IMM1 = 0 (no back edge), `NOP 0` as one slot, and the wrap from PC 31 to 0 | [TOP-HAZ-3], [TOP-ISA-4], [TOP-ISA-12], [TOP-ISA-13] |
| `test_rule_jumps` | a nested JUMP ([TOP-ISA-6]), a JUMP after a JUMP and at a JUMP's target ([TOP-ISA-7]), IMM0 out of range ([TOP-ISA-14]): each rejected with its rule | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] |
| `test_rule_jump_text_rules` | the guide's text rules (#145): a JUMP with IMM1 = 0 whose target is a JUMP, or whose offset spans a JUMP, breaks nothing; a JUMP word after an illegal JUMP, and an illegal JUMP in a body, are [TOP-ISA-14] only; an illegal JUMP word after or at the target of a legal JUMP is [TOP-ISA-7] and [TOP-ISA-14]; case 9's shape is [TOP-ISA-7] only, and with IMM1 ≥ 1 also [TOP-ISA-6]; the guide's worked case "where the options differ" is accepted | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-13], [TOP-ISA-14] |
| `test_rule_jump_rules_model` | the findings on all 41370 programs of [jump_rules.py](../doc/examples/jump_rules.py) (1 to 4 words from MOV, EXIT, `JUMP -a, b`, a = 0 to 3, b = 0 to 2, then EXIT) equal its text-rule model's, pair by pair | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] |
| `test_rule_guide_programs` | the guide's GEMV and ReLU examples (with *n* filled in) are accepted; its cases 6 to 9 are rejected with the rule each breaks, and accepted with that rule waived | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] |
| `test_rule_waivers` | each waiver lets exactly its rule through and still reports it | [TOP-HAZ-3], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] |

## The reference model's interface

Tasks #114 (functional core) and #115 (cycle level). The model is what the
system testplan's [Reference model](README.md#reference-model) describes:
Python, from the spec, bit-exact, cycle-level, taking the same per-cycle
inputs as the RTL. Its public interface, fixed here so that M4's cocotb
testbench, the unit tests and the ANEMOS comparison all use the same one
(a sketch; names may gain fields, not lose them):

```python
model = Model(masks=False)            # starts with no defined state ([TOP-IF-13])
out = model.step(CycleIn(...))        # one cycle: its outputs, then the rising edge

@dataclass
class CycleIn:                        # every input of interfaces.md, for cycle t
    rst_n: int
    trig_valid: int; trig_row: int; trig_col: int
    bank_rd_data: int | None          # what the bank drives in cycle t (None: nothing)
    cfg_wr_en: int; cfg_wr_sel: int; cfg_wr_idx: int; cfg_wr_data: int
    dbg_rd_sel: int; dbg_rd_idx: int

@dataclass
class CycleOut:                       # what the unit drives during cycle t
    defined: bool                     # False up to and including the first reset cycle
    busy: int | None                  # [TOP-IF-7]
    err_illegal: int | None           # [TOP-ISA-24]
    bank_rd: BankRead | None          # en = 1: sel, row, col ([TOP-IF-2])
    bank_wr: BankWrite | None         # en = 1: sel, row, col, data, mask ([TOP-IF-3])
    rf_write: RfWrite | None          # the S5 write or the configuration write that
                                      # takes effect: file, index, data, mask, source
    dbg_rd_data: int | None           # [TOP-IF-11], [TOP-IF-12]; None: not predicted
    slot: Slot | None                 # what S1 issued: pc, word, kind (trace only)
    reports: list[Report]             # raised in cycle t
    predicting: bool                  # False from an unwritten read on ([TOP-ARCH-9])
    operand_reads: list[OperandRead]  # (#115) the operand values read in t: the S2
                                      # sources and MAC's S4 accumulator, per instruction
    in_flight: tuple                  # (#115) (stage, slot PC) of the entries in S2 to S5
                                      # (trace only)

@dataclass
class Report:
    cycle: int; pc: int | None
    kind: str                         # "unwritten-read" or "rule-break"
    rule: str                         # "TOP-HAZ-3", "TOP-ARCH-5", ...
    detail: str
```

- **Cycles.** `step` evaluates cycle *t* from the state held during it and
  `CycleIn` of *t*, returns `CycleOut` of *t*, then applies the edge at the
  end of *t* ([TOP-ARCH-11]), reset last of all ([TOP-IF-4]). `dbg_rd_data`
  is combinational in *t* and write-through ([TOP-IF-12]).
- **The bank is outside the model**, as on the RTL. `bank.py` is the v1 bank
  of [VER-14] ([theory of operation](../doc/theory_of_operation.md#the-v1-bank)):
  it samples `bank_rd` at the end of the cycle, drives the data through the
  next one, applies a write first on the same edge, ignores the ports while
  their enable is 0 and ignores `bank_wr` up to and including the first
  reset cycle. One loop drives both, the model here and the RTL in M4:

  ```
  for each cycle t:
      cin.bank_rd_data = bank.data_out()       # from the request sampled at the end of t-1
      out = model.step(cin)
      bank.edge(out.bank_wr, out.bank_rd)      # write first, then sample the read
  ```
- **Before the first reset.** `defined` is False and every prediction None
  up to and including the first cycle with `rst_n` = 0; the model's state
  starts at the edge that ends it, every written flag clear ([TOP-IF-13],
  [TOP-ARCH-5]).
- **Written flags.** One per entry of the five files, set by an S5 write or
  a configuration write that takes effect, never cleared. A program read of
  an entry whose flag is clear (an S2 source read, a MAC accumulator read in
  S4, the CRF entry of an executed slot) makes an `unwritten-read` report,
  and from that cycle on `predicting` is False: the model doesn't know the
  value ([TOP-ARCH-9]), so the caller stops comparing. A debug read of such
  an entry returns `dbg_rd_data` = None and no report.
- **Rule breaks** of [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7],
  [TOP-ISA-14], [TOP-IF-6] and [TOP-IF-13] (every programming rule of the
  guide's [Programming rules](../doc/programmers_guide.md#programming-rules),
  which says the reference model reports each) make a `rule-break` report
  in the cycle of the violating slot or write, counted as the rule counts
  (slots for the hazards), and the model then applies the rule's defined
  outcome and goes on predicting. [TOP-ISA-6] and [TOP-ISA-7] are the
  run-time checks of the guide's
  [JUMP rules: the text and the run](../doc/programmers_guide.md#jump-rules-the-text-and-the-run).
  [TOP-IF-13] is a trigger (outside a reset cycle, where [TOP-IF-1] ignores
  it; spec gap #161) or a configuration write up to and including the first
  reset cycle;
  a [TOP-IF-6] report is any cycle with `cfg_wr_en` = 1 and `busy` = 1 or
  `trig_valid` = 1, whatever its select and index.
  The hazards count slots only between resets
  ([counting slots across a reset](../doc/theory_of_operation.md#counting-slots-across-a-reset),
  #125): the model clears its slot history for [TOP-HAZ-3] and [TOP-HAZ-6]
  at the edge that ends a cycle with `rst_n` = 0, so a slot issued before
  that cycle is never the producer of one issued after it. Two slots with
  no reset cycle between them count as usual, even if a later reset removes
  them, and the break is reported in the cycle of the violating slot: a
  verdict never waits on a later cycle.
  Illegal instructions ([TOP-ISA-2], [TOP-ISA-24], [TOP-ISA-26]) are not
  reports: they are legal behaviour with an outcome. The one exception is a
  JUMP outside [TOP-ISA-14], which is also a broken programming rule and
  is reported under [TOP-ISA-14] (#115).
- **What VER-1 compares** (M4): `bank_wr`, `rf_write` of source S5,
  `err_illegal`, `busy`, `bank_rd`, and debug reads. How the RTL's S5
  writes are observed is M4's testbench, through the names `pcu_datapath`'s
  doc fixes for its write enables.
- **Mask marks** (#119): with `masks=True`, every 16-lane value carries a
  16-bit mark (bit *l* for lane *l*) and every SRF value one bit, set and
  carried as the system testplan says
  ([ANEMOS kernel translation](README.md#anemos-kernel-translation-ver-2)).
  `bank_wr.mask` and `rf_write.mask` carry them out, and
  `OperandRead.marks` gives each operand's. As built: the rules are
  `masks.py`'s, called in S2 (the sources' marks, write-through like their
  values) and S4 (MAC's accumulator, and the result's mark); the bank's
  marks come in through `step(cin, bank_rd_mask=...)`, a keyword and not a
  `CycleIn` field, since it is no input of the unit; `Bank` keeps a
  column's marks with its data and `Harness` passes them. Off, the marks
  are all 0 and nothing is computed.
- **Harness** (`harness.py`): the host side for tests that don't need to
  drive cycles one by one: `reset()`, `load(file, idx, value)` (a
  configuration write while idle), `program(words)` (the CRF),
  `run(triggers, bubbles=...)`, `drain()` (cycles until `busy` = 0),
  `read(file, idx)` (a debug read). Every unit test of the model goes
  through it or through `step`.

**Functional core first (#114).** `model_core.py` holds the state, the
flags, decode (through `isa.py`) and what one slot does, with no timing.
#114 drives it from a stand-in `Model` that executes each slot completely
in its S1 cycle. Its tests use only programs that keep every programming
rule and look only at results, not cycles, so they pass unchanged when #115
puts the real pipeline under the same `Model` interface. The zero-latency
mode stays as `Model(inorder=True)`: the cycle level is checked against it
(`test_random_inorder`). As built (#114): the stand-in runs each slot's
whole datapath in the cycle after its trigger, not in its S1 cycle, since
the bank's data arrives then ([TOP-IF-2]) and the bank stays outside the
model; `busy`, `err_illegal`, `bank_rd`, the configuration gate and the
debug read already follow their cycle rules. The SRF paths of
`test_relu_exhaustive` and `test_copy_bits_exhaustive` move one value per
instruction, so all 65536 patterns go through `model_core.execute` (the
code `step` runs for a slot) and a seeded 2048 through `step`, to keep the
CI budget ([review page](doc/model.md)).

**The cycle level (#115).** `Model()` is now the cycle level (`inorder`
defaults to False); `Model(inorder=True)` is the stand-in. Each slot is an
entry that moves through S2 to S5 one cycle at a time ([TOP-PIPE-4]),
calling `model_core`'s stage functions in their stages: `read_sources` in
S2 through a write-through view of the register files, `mult_stage` in
S3, `add_stage` in S4 (MAC's accumulator, write-through), `result_write`'s
write in S5. Every #114 test passes unchanged on it; the only changes to
them are the reports #115 adds (a [TOP-ISA-14] report for an illegal
JUMP, [TOP-ISA-6] and [TOP-ISA-7] in the guide's cases 8 and 9, a
[TOP-IF-6] report for the write with a trigger in `test_written_flags`).
In a reset cycle the S5 entry writes and the entries in S2 to S4 still
read (case J's table shows the read) but are removed; a read there of an
entry never written makes no report, since its value reaches no output.
`operand_reads` gives every operand value an instruction reads, for checks
that need operands (#119's NaN check). `in_flight` is a trace of the
pipeline for [TOP-PIPE-4] and the busy tables
([review page](doc/model_cycle.md)).

## What "against plain NumPy maths" means

M3's goal is a model "unit-tested against plain NumPy maths". Here that
means:

1. **Expected results come from NumPy, written in the test, per lane.** For
   each instruction a test loads the operands, runs the instruction on the
   model, and compares the destination, bit for bit, with a value it
   computes itself from the same operands with NumPy `float16` arrays.
2. **One rounding per operation** ([TOP-FP-3]): each `+` and `×` is its own
   NumPy `float16` operation, never fused and never in a wider type:
   - ADD `a + b`, MUL `a * b`;
   - MAD `(a * b) + c`, the product a `float16` array first;
   - MAC `acc + (a * b)`, a chain of MACs accumulated in program order.

   NumPy rounds each `float16` operation correctly (the
   [theory of operation](../doc/theory_of_operation.md#fp16-arithmetic)
   explains why its float32 step is harmless). Operands are `float16`
   arrays, never Python floats, and the oracle runs under
   `np.errstate(all="ignore")`.
3. **NaN as 0x7E00** ([TOP-FP-6]): every NaN the oracle gets is replaced by
   0x7E00 before the comparison, never compared with NumPy's own NaN bits.
   Applying it after each operation or once at the end gives the same bits,
   since a NaN product makes a NaN sum.
4. **ReLU by the sign bit** ([TOP-FP-8]): `np.where(np.signbit(x),
   np.float16(0), x)` on the bit patterns, which is +0 for −0 and for every
   NaN with the sign bit set; never `np.maximum(x, 0)`.
5. **Data movement copies bits** ([TOP-FP-9]): the expected value of a MOV
   or FILL is the source's bits (after ReLU, lane 0 or broadcast as the
   instruction says), never a NumPy round trip.
6. **Independent of the model.** The oracle is `unit/np_oracle.py`. It
   imports NumPy and nothing else: not `env/`, not `fp16_bits.py`.
   `test_oracle_independent` parses its imports and fails otherwise. Lane
   routing (which lane, which entry, broadcast, lane 0) is written in each
   test from the spec's table for that instruction, not from model code.
7. **Plus the model's own structured and exhaustive checks** where they are
   cheap: all 65536 patterns through ReLU and through every copy path, every
   NaN pattern as each operand of each arithmetic instruction, the operand
   class grid, and directed cases that tell unfused from fused and one
   accumulation order from another (below).

This is not [VER-3] itself: VER-3 checks kernels on the RTL against NumPy,
with its error bound, in M5. The same `np_oracle.py` serves it then.

**Worked example: `test_unfused_witness`.** One lane of `MAD GRF_A[0],
GRF_A[1], GRF_B[1], SRF_A[1]` with GRF_A[1] = GRF_B[1] = 0x3C02 (1 +
2⁻⁹) and SRF_A[1] = 0xBC00 (−1):

| Step | Unfused, the oracle ([TOP-FP-3]) | Fused, for contrast |
|---|---|---|
| product | `a * b` = 1 + 2⁻⁸ + 2⁻¹⁸, rounds to 0x3C04 (1 + 2⁻⁸) | kept exact |
| sum | 0x3C04 + 0xBC00 = 2⁻⁸ = **0x1C00** | 2⁻⁸ + 2⁻¹⁸, rounds to 0x1C01 |

The test loads the three entries with configuration writes, runs the MAD
and EXIT, drains, reads GRF_A[0] through the debug port, and expects 0x1C00
in that lane (computed in the test as above with NumPy, not typed in); a
fused model gives 0x1C01 and fails. The accumulation order has its own
witness: `MAC GRF_B[0], GRF_A[1], GRF_B[1]` twice, with GRF_B[0] = 0x3C00
(1) and each product 2⁻¹¹ (GRF_A[1] = 0x1000, GRF_B[1] = 0x3C00). In program
order each sum is a tie that rounds to even, so GRF_B[0] stays 0x3C00;
adding the two products first would give 0x3C01. Both cases were computed
with NumPy 2.5.1 in `.venv` while writing this plan.

## Model tests

Every test below runs through `Model` and the harness, loads every entry it
reads first (so no `unwritten-read` report is expected unless the test is
about one), and fails on any report it doesn't expect. Operands are drawn
from the seed, weighted to the FP16 classes of `fp16_bits.py`, with
distinct values per lane so that a wrong lane or a missing broadcast shows.

### `test_model_ops.py` and `test_model_fp.py`: per instruction (#114)

| Test | What it checks | IDs |
|---|---|---|
| `test_mov_pairs` | each of the 20 legal (src, dst) pairs with R = 0: vector copy, SRF broadcast to 16 lanes, GRF → SRF lane 0, scalar copy, bank load, bank store | [TOP-ISA-15], [TOP-ISA-11], [TOP-ISA-29], [TOP-FP-9] |
| `test_mov_relu_pairs` | the same 20 with R = 1, ReLU after lane 0 is selected for GRF → SRF (lane 0 negative with the others positive, and the reverse) | [TOP-ISA-30], [TOP-FP-8] |
| `test_fill_pairs` | the four bank load and store pairs, R = 0 and R = 1 alike | [TOP-ISA-16] |
| `test_relu_exhaustive` | all 65536 patterns through `MOV(RELU)` (GRF, bank and SRF destinations), against the sign-bit oracle | [TOP-FP-8] |
| `test_copy_bits_exhaustive` | all 65536 patterns, the 2046 NaNs among them, through MOV with R = 0 (GRF → GRF, load, store, GRF → SRF, SRF → GRF, SRF → SRF) and FILL (R = 0 and 1): unchanged, never 0x7E00 | [TOP-FP-9] |
| `test_add` | every legal (dst, src0, src1) of ADD, against `a + b` | [TOP-ISA-17], [TOP-FP-2] |
| `test_mul` | every legal combination of MUL, against `a * b` | [TOP-ISA-18], [TOP-FP-2] |
| `test_mad` | every legal combination of MAD, SRC1# 1 to 7 with a bank src1, distinct SRF_A entries, against `(a * b) + c` | [TOP-ISA-19], [TOP-ISA-20], [TOP-ISA-22], [TOP-FP-3] |
| `test_mac` | every legal pair of MAC, into several GRF_B entries, chains of back-to-back MACs, against `acc + (a * b)` in program order | [TOP-ISA-21], [TOP-ISA-22], [TOP-FP-3], [TOP-HAZ-4] |
| `test_unfused_witness` | the MAD and MAC witnesses above | [TOP-FP-3] |
| `test_srf_broadcast` | every SRF source of ADD, MUL, MAD (SRF_M and the SRF_A addend), MAC and MOV into a GRF, against GRF operands whose lanes all differ | [TOP-ISA-11] |
| `test_lane_numbering` | lane *l* is bits 16*l* + 15 to 16*l*: lane-indexed operands give lane-indexed results in every lane-wise instruction | [TOP-ISA-29], [TOP-ARCH-2] |
| `test_fp_classes` | ADD, MUL, MAD, MAC over the class grid: ±0, ±smallest and largest subnormal and normal, ±Inf, NaNs; ties, overflow to ±Inf, subnormal results; x + (−x) = +0, (−0) + (−0) = −0, the product's sign | [TOP-FP-1], [TOP-FP-2], [TOP-FP-4], [TOP-FP-5] |
| `test_nan_canonical` | every NaN pattern as each operand of ADD, MUL, MAD (product and addend) and MAC (product and accumulator), and 0 × ±Inf, Inf − Inf: the result is exactly 0x7E00 | [TOP-FP-6] |
| `test_guide_kernels` | the guide's GEMV partial sum and in-place ReLU loop, on random data, against NumPy written in the test (sequential `float16` accumulation; sign-bit ReLU) | [TOP-FP-3], [TOP-FP-8], [TOP-ISA-3] |
| `test_oracle_independent` | `np_oracle.py` imports only NumPy | – |

### `test_model_control.py` and `test_model_flags.py` (#114)

| Test | What it checks | IDs |
|---|---|---|
| `test_ignored_fields` | random legal instructions with random values in every ignored field (unused bits, a bank operand's index, SRC2 of ADD, MUL and MAC, IMM1 of NOP, IMM0 and IMM1 of EXIT, R of FILL) give the results of the assembled word, `err_illegal` = 0 | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16], [TOP-ISA-25] |
| `test_illegal_classes` | each class of [VER-8] (reserved opcode, reserved operand code in a used field, combination outside `legal`, A = 1, MAD SRC2 ≠ SRF_A in all 7 values, JUMP IMM0 out of range at several PCs, every JUMP at PC 0, an out-of-range JUMP held over from another JUMP): one slot, no write, no bank access, loop state and NOP counter unchanged (also inside a loop body), PC + 1, `err_illegal` set and sticky | [TOP-ISA-2], [TOP-ISA-23], [TOP-ISA-24], [TOP-ISA-26] |
| `test_control_nop` | NOP 0, 1, 2 and 255: the next instruction issues on the trigger after the last NOP slot; `NOP 0` takes one slot | [TOP-ISA-12], [TOP-PIPE-3] |
| `test_control_jump_table` | each row of the loop-state table; IMM1 = 0 (body once, state stays clear, a later JUMP starts its own loop), 1 and 2047; the body runs IMM1 + 1 times; the JUMP takes no slot; IMM0 = PC and IMM0 = 1; the guide's `JUMP -1, 2` trace, read from the text | [TOP-ISA-3], [TOP-ISA-4], [TOP-ISA-13], [TOP-ISA-14], [TOP-ARCH-10] |
| `test_control_jump_broken` | the guide's cases 6 to 9, slot by slot against the bankside columns of its tables (case 8 run for 14 slots, then reset) | [TOP-ISA-26], [TOP-ISA-27], [TOP-ISA-28], [TOP-ISA-6], [TOP-ISA-7] |
| `test_control_exit` | EXIT then a new run from CRF[0]; EXIT inside a loop body leaves the next run's loop state clear | [TOP-ISA-5] |
| `test_pc_wrap` | a 32-word program with no EXIT goes from PC 31 to 0 | [TOP-ISA-8] |
| `test_written_flags` | an S2 read, a MAC accumulator read and an executed CRF entry never written each make one `unwritten-read` report and stop predicting; a debug read of one doesn't; a configuration write and an S5 write set the flag; reset clears none | [TOP-ARCH-5], [TOP-ARCH-9] |

### `test_model_cycle.py`, `test_model_hazards.py`, `test_model_ports.py` (#115)

| Test | What it checks | IDs |
|---|---|---|
| `test_timing_one_instruction` | each kind of instruction issued in cycle *c* writes in *c* + 4 and no other cycle, a bank store to its own trigger's address; NOP, EXIT and an illegal word write nothing; cases H, H′ and I of the theory of operation: one write per cycle, in program order | [TOP-PIPE-1], [TOP-ARCH-4], [TOP-ARCH-8] |
| `test_every_slot_entry` | an instruction, an illegal word, EXIT, each NOP slot and the `NOP 1` slot of [TOP-ISA-27] each make one entry, in S2 to S5 in the next four cycles; a JUMP makes none; bubbles make none (10 runs, random bubbles); `busy` from the entries, the NOP slots left and the loop state | [TOP-PIPE-4], [TOP-PIPE-2], [TOP-ISA-4], [TOP-ISA-27], [TOP-IF-1], [TOP-IF-7] |
| `test_random_inorder` | 80 random legal programs (the assembler's rule checks on; loops, both banks, NOPs where [TOP-HAZ-3] needs them), random bubbles, one bank row, random columns: no report, and the cycle-level model's final registers, bank columns and sequence of writes equal `Model(inorder=True)`'s; each write 4 cycles after an instruction's slot. Runs whose addresses break [TOP-HAZ-6] are drawn again and counted | [TOP-PIPE-1], [TOP-PIPE-2], [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ARCH-3] |
| `test_hazard_cases` | cases A and D of the theory of operation, read from its tables: per cycle the slot, every S2 read and its value, MAC's S4 accumulator read, the S5 write and no write in other cycles, the "after the edge" column (through the write-through debug port) | [TOP-HAZ-1], [TOP-HAZ-2], [TOP-HAZ-3], [TOP-HAZ-4], [TOP-ARCH-11] |
| `test_hazard_sweep` | *k* = 1 to 4 for an S2 source (8 producers) and the MAC accumulator (6 producers): "old value" or "ok" as the sweep table, read from the text, says; one [TOP-HAZ-3] report exactly when *k* < 3, none for the accumulator | [TOP-HAZ-1], [TOP-HAZ-2], [TOP-HAZ-3], [TOP-HAZ-4] |
| `test_haz5_broken` | case B from its table (2.0) and case C (4.0), one `TOP-HAZ-3` report each in the consumer's slot cycle; 60 random rule-breaking programs: every S2 read returns the newest write whose S5 cycle is its cycle or earlier, and one report per violating slot (found in the test from the assembler's `reads_writes`) | [TOP-HAZ-5], [TOP-HAZ-3] |
| `test_bank_hazard_cases` | cases E (store first on the shared edge) and F (0.5: the older store in flight) from their tables, cell by cell; F's one [TOP-HAZ-6] report | [TOP-HAZ-6], [TOP-HAZ-7], [TOP-IF-3] |
| `test_bank_hazards` | case G (0.25) and its report; the bank sweep *k* = 1 to 6 for each bank, a load and an ALU bank source as the reader, the same column and another: old data and one report below *k* = 4, the stored data from *k* = 4 | [TOP-HAZ-6], [TOP-HAZ-7], [TOP-IF-3] |
| `test_hazard_reset_cases` | cases J (the MOV removed: GRF_B[0] = 1.0) and K (written in the reset cycle: 4.0) from their tables, no report | [TOP-HAZ-3], [TOP-IF-4] |
| `test_hazard_reset_bank_cases` | cases L (0.5) and L′ (0.75) from the text, no report | [TOP-HAZ-6], [TOP-IF-4] |
| `test_hazard_reset_count` | a register pair and a bank pair at *k* = 1 to 4, with one reset cycle before the producer, between the two slots, or 1 to 4 cycles after the consumer: a report in the consumer's slot cycle exactly when the reset is not between them and *k* is below the limit (also when the reset then removes both); the consumer's read is the newest write that happens with an S5 cycle no later than the read; it writes exactly when its S5 cycle is not after the reset; with no report, as in-order execution of the slots not removed | [TOP-HAZ-3], [TOP-HAZ-6], [TOP-HAZ-5], [TOP-HAZ-7], [TOP-IF-4] |
| `test_three_grfb_ports` | a MAC, then 2 slots later `ADD GRF_A[0], GRF_B[1], GRF_B[2]` (and the MUL) with and without an S5 write to GRF_B[2] in that cycle: three different entries read in one cycle, each its own value | [TOP-ARCH-10] |
| `test_rule_reports` | each of [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14], [TOP-IF-6] and [TOP-IF-13] broken once makes exactly one report, at the violating slot or write; random legal runs make none (`test_random_inorder`) | [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14], [TOP-IF-6], [TOP-IF-13] |
| `test_busy_cases` | cases P, Q and S of interfaces.md, read from the text: per cycle the slot, the entries in S2 to S5, the NOP slots left and `busy`; then, one run per row, a configuration write in that cycle, which takes effect or is ignored (one `TOP-IF-6` report) as the last column says | [TOP-IF-7], [TOP-IF-8], [TOP-IF-6], [TOP-PIPE-4], [TOP-ISA-12] |
| `test_busy_loop_and_stop` | R (`loop_active` holds `busy` through bubbles) and T (stopped inside a loop, then reset) written in the test from [TOP-IF-7] | [TOP-IF-7], [TOP-IF-4] |
| `test_busy_falling_edge` | 40 random trigger sequences with random resets over programs of MOV, illegal words and EXIT: `busy` in every cycle as the rule gives it from the trigger and reset cycles alone (so the rising and falling edges, and 0 after a reset) | [TOP-IF-7] |
| `test_err_illegal_timing` | 0 in the illegal word's S1 cycle, 1 from the next; sticky through EXIT and new runs; 0 after reset, also with an illegal word and a trigger in the reset cycle; a held-over JUMP's `NOP 1` leaves it 0 | [TOP-ISA-24], [TOP-IF-4], [TOP-ISA-27] |
| `test_reset_in_flight` | reset with entries in S2 to S5, inside a loop and inside a multi-cycle NOP: the S5 entry writes (a register file, and a bank in a variant), the others don't; control state cleared, register files kept | [TOP-IF-4], [TOP-IF-3], [TOP-ARCH-5], [TOP-PIPE-4] |
| `test_trigger_in_reset` | a trigger in a reset cycle, also two in a row, with a bank source and with an illegal word at the PC: `bank_rd` None, no entry, `err_illegal` 0, the next slot fetches CRF[0] | [TOP-IF-1], [TOP-IF-2], [TOP-IF-4] |
| `test_cfg_writes` | every select 0 to 7 × index 0 to 31 while idle: `cfg_wr_data[W−1:0]` written, bits above *W* ignored; selects 4 to 6 and indices 8 to 31 of a GRF or SRF change nothing (not modulo 8); the written flag set only by a write that takes effect | [TOP-IF-5], [TOP-IF-9], [TOP-IF-10], [TOP-ARCH-4] |
| `test_cfg_ignored` | writes in cycles with `busy` = 1 or `trig_valid` = 1, every select: ignored; the *c* + 2, *c* + 4, *c* + 5 case; an S5 write to the same entry in the same cycle goes ahead; the first trigger's cycle; one `TOP-IF-6` report each | [TOP-IF-8], [TOP-IF-6] |
| `test_dbg_reads` | every select and index: zero-extended above *W*, 0 for an unused select or index; the value being written in the cycle of an S5 write and of a configuration write that takes effect, not of an ignored one; None for an entry never written | [TOP-IF-11], [TOP-IF-12], [TOP-IF-9], [TOP-HAZ-1] |
| `test_first_reset` | `defined` False up to and including the first reset cycle (a late first reset after 0 to 8 cycles, with and without a trigger in it), one `TOP-IF-13` report per trigger or configuration write before it; then `busy` 0, `err_illegal` 0, no `bank_wr`, a configuration write takes effect, a trigger fetches CRF[0]; flags start clear | [TOP-IF-13], [TOP-ARCH-9], [TOP-ARCH-5] |
| `test_bank_ports` | `bank_rd` in the S1 cycle with the trigger's address and the bank named; `bank_wr` in the S5 cycle with the store's own trigger's address, with other columns on later triggers and with no trigger in the S5 cycle | [TOP-ARCH-6], [TOP-ARCH-8], [TOP-IF-2], [TOP-IF-3] |
| `test_bank_model` | `bank.py` alone: data in the cycle after the request; write first on the same edge, same bank or not; enables 0 ignored; writes ignored up to and including the first reset cycle | [TOP-IF-2], [TOP-IF-3], [TOP-IF-13] |
| `test_exit_loop_cleared` | cases G and H of #155 (EXIT reached with `loop_active` = 1 through a CRF write between two triggers): slot by slot, the loop state after each slot; `busy` falls 5 cycles after the EXIT, the second kernel loads and its MOV runs 3 times. Written into the test from PR #160's tables, which haven't merged | [TOP-ISA-5], [TOP-IF-6], [TOP-IF-7], [TOP-IF-8] |

## Translator, streams and runner

Task #118. The translation is the system testplan's
[ANEMOS kernel translation](README.md#anemos-kernel-translation-ver-2).
In M3 the kernels are written by DV (directed: one per instruction and small
vector kernels, #119); ANEMOS's own kernel generators at scale are M5.

**A kernel** is a name, its ANEMOS instruction words (in ANEMOS's layout,
the [table](../doc/programmers_guide.md#anemoss-layout) of the guide), the
data it loads into the register files and the banks, and one bank address
per slot ANEMOS executes other than a JUMP fetch, in execution order (a
`NOP n` has *n*). `anemos_stream.py` builds both command streams from it:

- **ANEMOS's**: one command per cycle ([TOP-ISA-12]), with a command added
  for each JUMP fetch ([TOP-ISA-4]); RD for a slot without a bank store, WR
  for a store (ANEMOS's convention; read, not run).
- **bankside's**: one trigger per bankside slot of the translated kernel,
  with the address ANEMOS used for the same instruction; inserted NOP slots
  get addresses drawn from the seed.

**The runner** (`anemos_runner.py`) runs a kernel on the pinned ANEMOS
build and returns its bank writes, in order, as (bank, row, column, data).
#118 took the `.sci0` route: ANEMOS's own `pim-cores`, driven by a command
file DV writes, with no Ramulator and no ANEMOS assembler. #112 found it
drivable that way and #116 ran every probe on it; ANEMOS's default
configuration has one unit per pseudo-channel, so it is one unit. A C++
testbench of DV's around one `imc_core`, planned first, would only add
DV's code between ANEMOS and the check. `pim-cores` has no bank, so the
runner keeps one: a column read after a store gets the stored lanes, by
running again with the stores of the previous run until the loads settle.
Every run has a time limit; a time-out is a [VER-2] exclusion only with
the model's verdict that a NaN reaches a MUL, a MAD or an SRF_A operand of
an ADD (`nan_check`, an interface #119 wires to the model), and a failure
otherwise. The runner also checks ANEMOS's decoder against the predicted
run at every command.

### `test_translate.py` (#118, runs in CI)

| Test | What it checks | IDs |
|---|---|---|
| `test_tr_layout` | the translator's ANEMOS field positions are the guide's layout table's, read from the text | [TOP-ISA-1] |
| `test_tr_guide_words` | the guide's three worked translations, read from the text (0x92100C24 → 0x92100314, 0x41008C00 → 0x41001300, 0x10001807 unchanged) | [TOP-ISA-1] |
| `test_tr_fields` | each row of the field table: OPCODE and operand codes copied, R moved from 15 to 12, indices ≤ 7 copied into the 3-bit fields, SRC1# of MOV and FILL 0, A copied; every other bit 0 | [TOP-ISA-1] |
| `test_tr_bank_index` | the index of a bank operand written as 0, MAD's SRC1# copied | [TOP-ISA-9], [TOP-ISA-20] |
| `test_tr_src2` | MAC's SRC2 set to 1, ADD's and MUL's to 0, MAD's copied (and SRF_A) | [TOP-ISA-1], [TOP-ISA-10], [TOP-ISA-23] |
| `test_tr_control_imms` | NOP, JUMP and EXIT words copied, except NOP's IMM1 and EXIT's IMM0 and IMM1 written as 0, and JUMP's IMM0 recomputed | [TOP-ISA-25] |
| `test_tr_assembler_form` | every translated word is the word the assembler writes for the same instruction | [TOP-ISA-1] |
| `test_tr_exclusions` | one kernel per reason, each reported by name with its reason: an index above 7, A = 1, a reserved code, MAD SRC2 ≠ SRF_A, a JUMP with IMM0 = 0 or above its PC, [TOP-ISA-6], [TOP-ISA-7], `NOP 0`, JUMP IMM1 = 0, MAD with a bank src0 and src1 = GRF_B, FILL, over 32 words after NOP insertion, a GRF_B-port window, another shared port's window, both [TOP-PIPE-1] windows (two writes in one cycle, a younger write landing first), a read before an older write lands and after a younger one has (#118), a column read fewer than 4 commands after a store, a read of an entry nothing wrote, a run that doesn't reach EXIT. Not tested: EXIT with `loop_active` = 1, which a run from PC 0 can't reach without breaking [TOP-ISA-6] (the body before a JUMP runs before the JUMP), so [TOP-ISA-6] excludes it first; the check is there for kernels that do | [TOP-ISA-2], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-12], [TOP-ISA-13], [TOP-ISA-16], [TOP-ISA-19], [TOP-ISA-23], [TOP-ISA-26], [TOP-ARCH-5], [TOP-ARCH-10], [TOP-PIPE-1], [TOP-HAZ-1], [TOP-HAZ-6] |
| `test_tr_exclusion_edges` | one command past each timing window and the bank window, the kernel is translated (the windows have no margin) | [TOP-ARCH-10], [TOP-PIPE-1], [TOP-HAZ-6] |
| `test_tr_timing_probes` | the windows computed from the timing table at the probes' measured distances: D22 (1 command after a MAC with register sources, 2 after one with a bank operand), D23 (affected for *d* = 1 to *L* for each of the 7 producers), D26's three pairs | [TOP-ARCH-10], [TOP-PIPE-1] |
| `test_tr_never_silent` | every kernel given is either translated or listed with a reason; the counts add up | – |
| `test_tr_report_counts` | the report counts each reason once per kernel, names every excluded kernel, and takes run-time exclusions (nan-timeout) | – |
| `test_tr_nop_insertion` | translated kernels pass the assembler's rule checks and [TOP-HAZ-6] along their stream, and the cycle-level model on the stream reports nothing (#119); every inserted NOP slot is needed (one fewer breaks [TOP-HAZ-3] or [TOP-HAZ-6], by those checks and by the model's report) | [TOP-HAZ-3], [TOP-HAZ-6] |
| `test_tr_nop_cut_back` | a pad on a loop's back edge makes an earlier pad one slot too long; it is cut back | [TOP-HAZ-3] |
| `test_tr_nop_insertion_bank` | [TOP-HAZ-6] across a loop's back edge, where ANEMOS's JUMP-fetch command makes 4 commands of bankside's 3 slots: one NOP slot, landed on by the JUMP | [TOP-HAZ-6], [TOP-ISA-4] |
| `test_tr_jump_recompute` | each JUMP still targets the same instruction, keeps [TOP-ISA-14] and [TOP-ISA-7] | [TOP-ISA-14], [TOP-ISA-7] |
| `test_tr_streams` | bankside's stream has one trigger per slot, ANEMOS's address for each instruction, none for a JUMP fetch; ANEMOS's has one command per cycle and one per JUMP fetch | [TOP-ISA-4], [TOP-ISA-12], [TOP-ARCH-6] |
| `test_tr_preserves_meaning` | random translatable kernels: bankside runs the same kernel instructions in the same order as ANEMOS (the assembler's walker against the probes' ANEMOS control model), each word as translated, with the same addresses; and the cycle-level model on the translated kernel and its stream gives the same bank writes, in order, and the same register contents as `Model(inorder=True)` on the kernel's own words in the original order (#119) | [TOP-HAZ-3], [TOP-HAZ-6], [TOP-PIPE-1] |

### `test_anemos_runner.py` (#118, marker `anemos`, local only)

| Test | What it checks | IDs |
|---|---|---|
| `test_runner_nop_exit` | a NOP and EXIT kernel runs and makes no bank write | – |
| `test_runner_store` | a load and a store of known data: one bank write, at the store's command's address, with the data | – |
| `test_runner_jump_commands` | the guide's `JUMP -1, 2` program takes 7 ANEMOS commands and 4 bankside slots | [TOP-ISA-4] |
| `test_runner_nop_cycles` | `NOP 3` in ANEMOS lasts 3 commands at one command per cycle | [TOP-ISA-12] |
| `test_runner_load_store` | a column loaded, doubled and stored three times by a loop: each pass reads what the previous one stored (the runner's bank) | [TOP-ARCH-6] |
| `test_runner_timeout` | a NaN into a MUL: the run hits the time limit; an exclusion only with the model's NaN verdict, a failure otherwise or with no verdict | [TOP-FP-6] |
| `test_runner_read_write_cycles` | with `early-read` and `late-read` switched off, ANEMOS gives what its timing table predicts, not program order: back-to-back MACs into one accumulator 2.0 (not 3.0; 3.0 one command further apart), a bank MAD's addend read after the next command's write 9.0 (not 2.0); so both are exclusions | [TOP-HAZ-1], [TOP-PIPE-1] |
| `test_runner_catches_wrong_prediction` | a wrong predicted run is refused (the runner's own check can fail) | – |
| `test_runner_layout` | the translator's ANEMOS field positions are the probes', which are checked against ANEMOS's headers | [TOP-ISA-1] |

## Masks and the comparison

Task #119, as the system testplan's masks paragraph says (below its
intended-differences table).

### `test_masks.py` (#119, runs in CI)

| Test | What it checks | IDs |
|---|---|---|
| `test_mask_relu_input` | `MOV(RELU)` into a GRF marks exactly the lanes whose input is 0xFC01 to 0xFFFF, not 0x8000 (#147), from a GRF, the bank and an SRF (broadcast): all 65536 inputs through the GRF rule, the edges and a seeded sample through the model | [TOP-FP-8] |
| `test_mask_relu_srf_bank` | `MOV(RELU)` into an SRF or a bank marks every lane whose input has the sign bit set; GRF → SRF looks at lane 0 only | [TOP-ISA-30], [TOP-ISA-29] |
| `test_mask_travels` | each rule of the paragraph: a lane-wise operation with a marked operand lane marks that result lane; GRF → SRF takes lane 0's mark; an SRF broadcast of a marked entry marks 16 lanes (an ADD, MUL or MAC source, MAD's addend, MOV into a GRF); a bank store keeps the marks with the column and a load brings them back; a write of unmarked values, a configuration write and a preload clear them | [TOP-ISA-11], [TOP-ISA-29] |
| `test_masks_off` | marks never change a value: random translated kernels with marked lanes give the same writes with masks on and off; off, every mark is 0 | – |
| `test_compare_nan_class` | a NaN matches any NaN; a NaN against a number, or a different number, is a mismatch; 0x0000 and 0x8000 are equal ([TOP-FP-5], ANEMOS's −0 bank write) | [TOP-FP-6], [TOP-FP-5] |
| `test_compare_masked` | marked lanes are skipped and counted; an unmarked mismatch fails and names the write, lane and both values; a missing write or another address is a mismatch | – |
| `test_nan_check` | the NaN verdict on the model, 14 cases: a NaN into MUL or MAD, read from an SRF (ADD's SRF_A, a MOV), in SRF_M[0], a marked lane into MUL: an exclusion; a NaN in a GRF or bank operand of ADD, a NaN accumulator of MAC, a NaN in an SRF entry nothing reads, a marked lane into ADD's GRF operand: not | [TOP-FP-6] |

### `test_vs_anemos.py` (#119, marker `anemos`, local only)

| Test | What it checks | IDs |
|---|---|---|
| `test_anemos_instr` | one directed kernel per instruction, 18 kernels (MOV in each pair kind, ADD, MUL, MAD and MAC in their operand kinds, NOP, JUMP, EXIT, −0 and NaN results of ADD): ANEMOS's bank writes equal the model's, NaN as a class, nothing marked | [VER-2] |
| `test_anemos_vectors` | small vector kernels on random data: add, multiply, ReLU, scale and bias in loops over columns, a GEMV partial sum | [VER-2] |
| `test_anemos_masked` | kernels that hit the ReLU differences (`MOV(RELU)` into a GRF, an SRF and a bank) and carry the marks through ADD, MAD's addend, MAC's accumulator, an SRF broadcast and the bank: the model's marks are the ones the VER-2 rows give for the kernel's data, write by write; the unmarked lanes agree; on some marked lane ANEMOS differs | [TOP-FP-8], [TOP-ISA-30] |
| `test_anemos_nan` | NaN kernels ANEMOS doesn't finish: excluded as `nan-timeout` by the model's verdict | [TOP-FP-6] |
| `test_anemos_excluded` | kernels the translator refuses (FILL, `NOP 0`, back-to-back MACs, the late addend read, MAD with a bank and GRF_B, an index above 7, JUMP IMM1 = 0, a shared port): named with their reason, not run | [VER-2] |
| `test_anemos_summary` | prints the counts: kernels given, run, agreeing; bank writes compared; marked lanes; exclusions by reason | – |

The excluded kernels and the masked-lane counts are reported with the
results, as [VER-2] requires (`-s` prints `test_anemos_summary`'s report).
The `rt_`-named runs of `test_anemos_runner.py` and the kernels here use
separate ANEMOS run folders by name, so the two files can run in one
session; two sessions at once would share them.

## Requirement coverage

Every `[TOP-...]` ID of the spec, with the unit tests above that check the
DV code's side of it, or why there are none. These tests check the
assembler, the model and the translator, not the RTL: the RTL's side is the
system testplan's [Requirement coverage](README.md#requirement-coverage).
The tests not named here check the DV code itself and no rule of the
spec: `test_oracle_independent`, `test_tr_never_silent`,
`test_compare_masked`, `test_masks_off`, `test_anemos_summary`,
`test_runner_nop_exit`, `test_runner_store`; and `test_anemos_instr`,
`test_anemos_vectors` and `test_anemos_excluded` are [VER-2] itself.

| ID | Rule | Unit tests | Not here, and why |
|---|---|---|---|
| [TOP-ARCH-1] | one bank pair, one bank per instruction | `test_legality_exhaustive` | |
| [TOP-ARCH-2] | 16 FP16 lanes | `test_lane_numbering`, every per-instruction test | |
| [TOP-ARCH-3] | one instruction per cycle | `test_random_inorder` (a slot in every cycle) | the 300 MHz target is a PPA result |
| [TOP-ARCH-4] | one write port per file | `test_timing_one_instruction`, `test_cfg_writes`, `test_cfg_ignored` | |
| [TOP-ARCH-5] | register files not reset; written flags | `test_written_flags`, `test_reset_in_flight`, `test_first_reset` | |
| [TOP-ARCH-6] | bank address from the trigger | `test_bank_ports`, `test_tr_streams` | |
| [TOP-ARCH-7] | at most one bank operand | `test_legal_counts`, `test_legality_exhaustive`, `test_asm_errors` | |
| [TOP-ARCH-8] | bank writes in S5, own trigger's address | `test_bank_ports`, `test_timing_one_instruction` | |
| [TOP-ARCH-9] | power-up value of an entry never written | `test_written_flags`, `test_first_reset` (the model doesn't predict it and stops) | the value itself is the RTL's: VER-15 (M4) |
| [TOP-ARCH-10] | read ports | `test_three_grfb_ports`, `test_control_jump_table` (zero-slot JUMP), `test_tr_exclusions` (GRF_B window) | the port count is RTL structure |
| [TOP-ARCH-11] | the rising edge; "end of cycle *t*" | `test_hazard_cases` (each update in the cycle after its edge) | the RTL's clocking is VER-17 |
| [TOP-PIPE-1] | five stages, every write in S5, in order | `test_timing_one_instruction`, `test_random_inorder`, `test_tr_exclusions`, `test_tr_preserves_meaning` | |
| [TOP-PIPE-2] | bubbles | `test_every_slot_entry`, `test_random_inorder` | |
| [TOP-PIPE-3] | NOP and JUMP slots | `test_control_nop` | |
| [TOP-PIPE-4] | every slot one entry | `test_every_slot_entry`, `test_busy_cases`, `test_reset_in_flight` | |
| [TOP-HAZ-1] | write-through | `test_hazard_cases`, `test_hazard_sweep`, `test_dbg_reads` | |
| [TOP-HAZ-2] | accumulator bypass | `test_hazard_cases` (case D), `test_hazard_sweep` | |
| [TOP-HAZ-3] | 2 slots between producer and consumer | `test_rule_haz3_distance`, `test_rule_haz3_paths`, `test_rule_waivers`, `test_hazard_sweep`, `test_hazard_cases`, `test_haz5_broken`, `test_rule_reports`, `test_tr_nop_insertion`, `test_hazard_reset_count`, `test_hazard_reset_cases` | counted only between resets (#125) |
| [TOP-HAZ-4] | MAC accumulator exempt | `test_rule_haz4_exempt`, `test_hazard_cases`, `test_mac` | |
| [TOP-HAZ-5] | outcome of a broken [TOP-HAZ-3] | `test_haz5_broken`, `test_hazard_reset_count` | |
| [TOP-HAZ-6] | 3 slots between a store and a read of its column | `test_bank_hazards`, `test_bank_hazard_cases`, `test_rule_reports`, `test_tr_nop_insertion`, `test_tr_exclusions`, `test_hazard_reset_count`, `test_hazard_reset_bank_cases` | not in the assembler: it depends on addresses; counted only between resets (#125) |
| [TOP-HAZ-7] | outcome of a broken [TOP-HAZ-6] | `test_bank_hazard_cases` (case F), `test_bank_hazards` (case G), `test_hazard_reset_count` | |
| [TOP-FP-1] | binary16 | `test_fp_classes` | |
| [TOP-FP-2] | correctly rounded, RNE | `test_add`, `test_mul`, `test_fp_classes` | |
| [TOP-FP-3] | MAC and MAD unfused | `test_mad`, `test_mac`, `test_unfused_witness`, `test_guide_kernels` | |
| [TOP-FP-4] | subnormals, overflow | `test_fp_classes` | |
| [TOP-FP-5] | IEEE special cases | `test_fp_classes`, `test_compare_nan_class` (±0 equal on bank writes) | |
| [TOP-FP-6] | canonical NaN 0x7E00 | `test_nan_canonical`, `test_compare_nan_class`, `test_nan_check`, `test_anemos_nan` | |
| [TOP-FP-7] | no exception flags | none | the model keeps no flags and the unit has no port for them: nothing to test |
| [TOP-FP-8] | ReLU on the sign bit | `test_relu_exhaustive`, `test_mov_relu_pairs`, `test_guide_kernels`, `test_mask_relu_input`, `test_anemos_masked` | |
| [TOP-FP-9] | MOV and FILL copy bits | `test_copy_bits_exhaustive`, `test_mov_pairs` | |
| [TOP-ISA-1] | unused bits; the assembler writes 0, GRF_B in MAC's SRC2 | `test_isa_formats`, `test_asm_guide_syntax`, `test_asm_guide_words`, `test_tr_guide_words`, `test_asm_zero_fill`, `test_asm_mac_src2`, `test_asm_roundtrip`, `test_ignored_fields`, `test_tr_fields`, `test_tr_assembler_form` | |
| [TOP-ISA-2] | illegal instructions | `test_isa_codes`, `test_legality_exhaustive`, `test_asm_guide_words`, `test_asm_errors`, `test_illegal_classes`, `test_tr_exclusions` | |
| [TOP-ISA-3] | loop state | `test_control_jump_table`, `test_guide_kernels` | |
| [TOP-ISA-4] | JUMP takes no slot | `test_control_jump_table`, `test_every_slot_entry`, `test_rule_haz3_paths`, `test_tr_streams`, `test_runner_jump_commands` | |
| [TOP-ISA-5] | EXIT | `test_control_exit`, `test_exit_loop_cleared` (cases G and H of #155: the clear seen) | |
| [TOP-ISA-6] | one loop at a time | `test_rule_jumps`, `test_rule_jump_text_rules`, `test_rule_jump_rules_model`, `test_rule_guide_programs`, `test_control_jump_broken`, `test_rule_reports`, `test_tr_exclusions` | |
| [TOP-ISA-7] | no JUMP at a JUMP's target or after a JUMP | `test_rule_jumps`, `test_rule_jump_text_rules`, `test_rule_jump_rules_model`, `test_rule_guide_programs`, `test_control_jump_broken`, `test_rule_reports`, `test_tr_jump_recompute` | |
| [TOP-ISA-8] | PC wrap | `test_pc_wrap` | |
| [TOP-ISA-9] | a bank operand's index ignored | `test_asm_zero_fill`, `test_ignored_fields`, `test_tr_bank_index` | |
| [TOP-ISA-10] | only MAD uses SRC2 | `test_legality_exhaustive`, `test_asm_mac_src2`, `test_ignored_fields`, `test_tr_src2` | |
| [TOP-ISA-11] | SRF broadcast | `test_srf_broadcast`, `test_mov_pairs`, `test_mask_travels` | |
| [TOP-ISA-12] | NOP slots, IMM0 = 0 as 1 | `test_control_nop`, `test_rule_haz3_paths`, `test_busy_cases`, `test_tr_streams`, `test_runner_nop_cycles` | |
| [TOP-ISA-13] | IMM1 = 0 never taken | `test_control_jump_table`, `test_rule_haz3_paths`, `test_rule_jump_text_rules`, `test_tr_exclusions` | |
| [TOP-ISA-14] | JUMP IMM0 between 1 and its PC | `test_jump_legality_by_pc`, `test_rule_jumps`, `test_rule_jump_text_rules`, `test_rule_jump_rules_model`, `test_control_jump_table`, `test_control_jump_broken`, `test_illegal_classes`, `test_rule_reports`, `test_tr_jump_recompute` | |
| [TOP-ISA-15] | MOV | `test_mov_pairs`, `test_asm_errors` | |
| [TOP-ISA-16] | FILL | `test_fill_pairs`, `test_copy_bits_exhaustive`, `test_asm_zero_fill`, `test_ignored_fields`, `test_tr_exclusions` | |
| [TOP-ISA-17] | ADD | `test_add`, `test_asm_errors` | |
| [TOP-ISA-18] | MUL | `test_mul`, `test_asm_errors` | |
| [TOP-ISA-19] | MAD | `test_mad`, `test_tr_exclusions` (the ANEMOS bug) | |
| [TOP-ISA-20] | MAD's addend index is SRC1# | `test_asm_mad_index`, `test_mad`, `test_tr_bank_index` | |
| [TOP-ISA-21] | MAC | `test_mac`, `test_asm_errors` | |
| [TOP-ISA-22] | the 16 source pairs of MAC and MAD | `test_legal_counts`, `test_mad`, `test_mac` | |
| [TOP-ISA-23] | MAD's SRC2 must be SRF_A | `test_legality_exhaustive`, `test_asm_guide_words`, `test_asm_errors`, `test_illegal_classes`, `test_tr_src2`, `test_tr_exclusions` | |
| [TOP-ISA-24] | the illegal outcome; `err_illegal` timing | `test_illegal_classes`, `test_err_illegal_timing` | |
| [TOP-ISA-25] | ignored IMM fields never illegal | `test_control_ignored_fields`, `test_ignored_fields`, `test_asm_raw_and_fields`, `test_tr_control_imms` | |
| [TOP-ISA-26] | JUMP IMM0 out of range is illegal | `test_jump_legality_by_pc`, `test_illegal_classes`, `test_control_jump_broken` | |
| [TOP-ISA-27] | a JUMP reached from a JUMP waits one slot | `test_control_jump_broken`, `test_every_slot_entry`, `test_err_illegal_timing` | |
| [TOP-ISA-28] | one loop state for every JUMP | `test_control_jump_broken` (case 8) | |
| [TOP-ISA-29] | lanes; GRF → SRF takes lane 0 | `test_lane_numbering`, `test_mov_pairs`, `test_mask_relu_srf_bank`, `test_mask_travels` | |
| [TOP-ISA-30] | R on every MOV pair | `test_mov_relu_pairs`, `test_mask_relu_srf_bank`, `test_anemos_masked` | |
| [TOP-IF-1] | one slot per trigger outside reset | `test_trigger_in_reset`, `test_every_slot_entry` | |
| [TOP-IF-2] | bank read timing; none in a reset cycle | `test_bank_ports`, `test_trigger_in_reset`, `test_bank_model` | |
| [TOP-IF-3] | bank write timing; write first on the same edge | `test_bank_hazards`, `test_bank_ports`, `test_reset_in_flight`, `test_bank_model` | |
| [TOP-IF-4] | reset wins at its edge | `test_reset_in_flight`, `test_trigger_in_reset`, `test_err_illegal_timing`, `test_hazard_reset_count`, `test_hazard_reset_cases`, `test_hazard_reset_bank_cases`, `test_busy_loop_and_stop` | |
| [TOP-IF-5] | configuration write timing | `test_cfg_writes` | |
| [TOP-IF-6] | host writes only while idle | `test_rule_reports`, `test_cfg_ignored`, `test_busy_cases`, `test_exit_loop_cleared` | |
| [TOP-IF-7] | `busy` | `test_busy_cases`, `test_busy_loop_and_stop`, `test_busy_falling_edge`, `test_every_slot_entry`, `test_exit_loop_cleared` | |
| [TOP-IF-8] | a write breaking [TOP-IF-6] is ignored | `test_cfg_ignored`, `test_busy_cases` | |
| [TOP-IF-9] | select codes | `test_cfg_writes`, `test_dbg_reads` | |
| [TOP-IF-10] | which configuration writes take effect | `test_cfg_writes` | |
| [TOP-IF-11] | what a debug read returns | `test_dbg_reads` | |
| [TOP-IF-12] | a debug read in the cycle of a write | `test_dbg_reads` | |
| [TOP-IF-13] | undefined before the first reset ends | `test_first_reset`, `test_bank_model`, `test_rule_reports` | the host rule (item 5) has no defined outcome to model; the model reports its break |
| [TOP-HIER-1] | modules and instance names | none | RTL structure; the model is one Python unit. VER-16 (M4) |
| [TOP-HIER-2] | stage ownership | none | RTL structure; the unit testplans of `pcu_ctrl` and `pcu_datapath` (M4) |
| [TOP-HIER-3] | the FP16 units | none | VER-4, done in M2 |
| [TOP-HIER-4] | `pcu_regfile` | none | RTL structure; its behaviour is [TOP-HAZ-1], above |
| [TOP-HIER-5] | the bypass is `grf_b`'s write-through | none | RTL structure; its behaviour is [TOP-HAZ-2], above |
| [TOP-HIER-6] | write-port select | none | RTL structure; its behaviour is [TOP-IF-8], above |
| [TOP-HIER-7] | debug read select | none | RTL structure; its behaviour is [TOP-IF-11], above |
| [TOP-HIER-8] | `busy` is an OR | none | RTL structure; its behaviour is [TOP-IF-7], above |
| [TOP-HIER-9] | one shared package | none | RTL structure, design review |
| [TOP-HIER-10] | `top` is the unit | none | RTL structure; VER-16 (M4) |

## Decisions

Each is **[bankside]**, DV's own; the PR lists the options weighed.

1. **Unit tests in `src/top/dv/unit/`**, not `dv/tests/` (opendv collects
   `test_*` there as cocotb tests) and not under `env/` (which is on the
   cocotb Python path).
2. **pytest configured inside the folder** (`unit/pytest.ini`,
   `unit/conftest.py`), no file at the repo root; no cache directory.
3. **`--seed`**, random by default and printed, one generator per test
   keyed on the seed and the test's id; CI uses `--seed 1`.
4. **ANEMOS tests skip themselves** without the build, so one command runs
   in CI and locally.
5. **The model's interface** as above: `step(CycleIn) → CycleOut`, the bank
   outside the model, reports instead of exceptions, `predicting` instead
   of stopping.
6. **The functional core runs zero-latency in #114** and stays as
   `Model(inorder=True)`, the reference the cycle level is checked against.
   From #115 `Model()` is the cycle level.
7. **The NumPy oracle imports nothing from `env/`**, enforced by a test.
8. **Assembler syntax beyond the guide's**: exact upper-case names,
   decimal or `0x` numbers, JUMP's offset written with its `-`, no labels,
   `.word` for raw words; `FILL(RELU)` rejected (R of FILL does nothing, so
   asking for it is a mistake). The guide's own syntax is accepted unchanged.
9. **The assembler's [TOP-HAZ-3] check covers one run** (PC 0 to EXIT,
   loops and the PC wrap included), not a back-to-back rerun through EXIT,
   which the model reports. It never spans a reset, and needs no more: a
   reset ends the count (#125) and restarts the program at PC 0, a new run.
10. **Rule waivers by name**, so a VER-10 stimulus breaks exactly the rule
    it means to.
11. **A kernel carries one address per executed slot**; both command
    streams are built from it.
12. **The runner drives ANEMOS's own `pim-cores` with a `.sci0` command
    file of DV's** (#118; the plan's first choice was a C++ testbench
    around one `imc_core`, with this as the fallback).
13. **The model reports every programming rule** of the guide's list,
    [TOP-ISA-14] and [TOP-IF-13] included, as that section says it does
    (#115); an illegal JUMP is then both an illegal instruction (its
    outcome) and a [TOP-ISA-14] report.
14. **A read in a reset cycle by an entry the reset removes** (S2 to S4)
    makes no `unwritten-read` report (#115): the value reaches no output,
    so predicting goes on.
15. **The marks are in the model** (`Model(masks=True)`), not in a
    separate pass over the model's trace (#119): they travel exactly where
    the values do, write-through and the accumulator bypass included,
    with no second copy of the datapath.
16. **The NaN verdict counts a marked lane** reaching a MUL or MAD operand,
    an SRF read or SRF_M[0] as a NaN case (#119): the model's value there
    isn't ANEMOS's, which may be a NaN (a negative NaN ANEMOS's ReLU
    keeps).

## Open points

- **pytest in `requirements-dev.txt`**: done (pytest 9.2.0, #140). CI
  installs `requirements-dev.txt` and runs the CI command (#113).
- **PyYAML in the opendv image**: checked by #113 with a throwaway cocotb
  test at opendv 0.1.6. The image has PyYAML 6.0.3 and NumPy 2.5.1, under
  Python 3.12.3.
- **ANEMOS facts read, not run**: the RD/WR convention of its commands was
  run by #112 and #116 and is the runner's; whether `imc_core` can be
  driven alone wasn't needed (decision 12).
