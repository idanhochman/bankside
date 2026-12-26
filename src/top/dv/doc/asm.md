# The assembler and its unit tests

Owner: DV. Task #113. Plan: [unit_testplan.md](../unit_testplan.md#the-isa-tables-and-the-assembler).

This page shows that the assembler (`src/top/dv/env/asm.py`) and the ISA
tables (`src/top/dv/env/isa.py`) do what the programmer's guide and the yaml
say, and that the unit tests that check them can fail. These are plain
pytest tests of Python code with no RTL under test, so the page has no
waveforms. Its proof is the worked examples (section 1), the test results
(section 2) and the faults the tests catch (section 3).

Everything on this page was produced at commit `38608d8` by these commands,
run from the repo root:

```
.venv/bin/python src/top/dv/doc/asm_toy.py          # section 1
.venv/bin/python -m pytest src/top/dv/unit --seed 1 # section 2 (the CI command)
.venv/bin/python src/top/dv/doc/asm_faults.py       # section 3
```

## What the code does

- `isa.py` reads `src/top/doc/bankside_isa.yaml` where it is, at import. It
  gives the field ranges, the opcode and operand codes, the legal operand
  combinations, `legality(word, pc)` ([TOP-ISA-2], [TOP-ISA-26]), and which
  fields each instruction ignores. The yaml states only in words what its two
  named constraints mean (`one_bank_operand`, `one_read_per_srf`), what
  `aam_set` means, and the JUMP rule. Those meanings are the only things
  written by hand here. A name the code doesn't know makes the import fail.
- `asm.py`:
  - `assemble(text, allow=())` returns the words, the source line of each PC,
    and every finding. It raises `AsmError` on any finding not waived.
  - `disasm(word, pc)` gives the word back as a line of text, with a note for
    each reason it is illegal and each ignored field that isn't what the
    assembler writes.
  - `encode(mnemonic, **fields)` builds a word from raw field values.
  - `check_rules(words)` checks the programming rules on raw words, so the
    translator (#118) can use it too.
- Each finding has a `check` (the waiver name: `illegal`, `HAZ-3`, `ISA-6`,
  `ISA-7`, `ISA-14`, or a kind of error that can't be waived: `syntax`,
  `name`, `index`, `imm`, `relu`, `mad-index`, `length`), a `rule` (the
  spec's ID), the line and the PC. For example:
  `line 4: TOP-HAZ-3: reads GRF_A[1] 2 slot(s) after PC 1 writes it (needs 3: 2 slots between)`.

How the rules are checked:

- **[TOP-HAZ-3]** is checked along the one run from PC 0. The checker runs
  the program's control flow slot by slot, as the guide defines it: the loop
  state of [TOP-ISA-3], a JUMP taking no slot, `NOP n` as *n* slots and
  `NOP 0` as one, the PC wrap from 31 to 0 (32-word programs only), an
  illegal word as a one-slot NOP, and a held-over JUMP's `NOP 1` slot
  ([TOP-ISA-27]). A consumer is rejected if it reads a GRF or SRF entry
  (src0, src1, MAD's SRF_A addend, a store's source) that was written fewer
  than 3 slots earlier. The MAC accumulator is exempt ([TOP-HAZ-4]). The
  control flow doesn't depend on data, so the run is a single path. It ends
  at EXIT, at the end of a program shorter than 32 words, or when a state
  repeats (case 8 never reaches EXIT). The path takes the loop's back edge
  IMM1 times and then falls through, so it covers both edges. The check stops
  at EXIT and never spans a reset (plan, decision 9). The #125 answer
  therefore doesn't change it.
- **[TOP-ISA-7]** is checked on the program text, as the rule is written: the
  target of every in-range JUMP, and the word after it, must not be a JUMP.
- **[TOP-ISA-6]** is also checked on the text. The body of a JUMP at PC *p*
  with IMM1 ≥ 1 is PC *p* − IMM0 to *p* − 1, and no in-range JUMP may sit in
  it. A JUMP with IMM1 = 0 starts no loop ([TOP-ISA-13]), so it has no body.
  This disagrees with one sentence of the guide, which spec gap #145 asks
  about (see "Decisions").
- **[TOP-ISA-14]** is a JUMP's IMM0 outside 1 to its PC, judged at its PC.

## 1. Worked examples (toy)

### Encoding: what `test_asm_zero_fill` checks

Two of the guide's words, taken apart with the yaml's bit ranges. The test
does the same for every legal combination (ADD 40, MUL 32, MAD 32, MAC 16,
MOV 20 × R, FILL 4). It reads the ranges from the yaml itself, not from
`isa.py`.

`MAD GRF_A[0], GRF_B[1], EVEN_BANK, SRF_A[5]` -> `0xA0630015` (guide, MAD worked cases)

| Field | Bits | Value | Why |
|---|---|---|---|
| opcode | 31-28 | 10 |  |
| dst | 27-25 | GRF_A |  |
| src0 | 24-22 | GRF_B |  |
| src1 | 21-19 | EVEN_BANK |  |
| src2 | 18-16 | SRF_A | MAD: the SRF_A code ([TOP-ISA-23]) |
| aam | 15-15 | 0 |  |
| dst_idx | 10-8 | 0 |  |
| src0_idx | 6-4 | 1 |  |
| src1_idx | 2-0 | 5 | MAD's SRC1#: the addend index ([TOP-ISA-20]) |
| unused | 0x00007888 | 0x00000000 | [TOP-ISA-1] |

`MAC GRF_B[0], EVEN_BANK, SRF_M[0]` -> `0xB3110000` (guide, Assembler syntax)

| Field | Bits | Value | Why |
|---|---|---|---|
| opcode | 31-28 | 11 |  |
| dst | 27-25 | GRF_B |  |
| src0 | 24-22 | EVEN_BANK |  |
| src1 | 21-19 | SRF_M |  |
| src2 | 18-16 | GRF_B | MAC: GRF_B, as the paper writes it ([TOP-ISA-1]) |
| aam | 15-15 | 0 |  |
| dst_idx | 10-8 | 0 |  |
| src0_idx | 6-4 | 0 | bank operand: 0 ([TOP-ISA-9]) |
| src1_idx | 2-0 | 0 |  |
| unused | 0x00007888 | 0x00000000 | [TOP-ISA-1] |

### [TOP-HAZ-3] along the run: what `test_rule_*` see

Theory of operation, case B. The ADD is 2 slots after PC 1's write of
GRF_A[1] (the theory doc says "breaks [TOP-HAZ-3]: k = 2 from PC 1"). PC 0's
write of the same entry is 3 slots back, so it is no finding:

| Slot | PC | Instruction | Reads | Writes |
|---|---|---|---|---|
| 0 | 0 | `MOV GRF_A[1], SRF_M[0]` | SRF_M[0] | GRF_A[1] |
| 1 | 1 | `MOV GRF_A[1], SRF_M[1]` | SRF_M[1] | GRF_A[1] |
| 2 | 2 | `NOP 1` | - | - |
| 3 | 3 | `ADD GRF_B[2], GRF_A[1], GRF_A[1]` | GRF_A[1] | GRF_B[2] |

- finding: line 4: TOP-HAZ-3: reads GRF_A[1] 2 slot(s) after PC 1 writes it (needs 3: 2 slots between)

The guide's ReLU loop with *n* = 2. The `NOP 2` takes slots 1 and 2, the JUMP
takes no slot, and the loop runs twice. The store reads GRF_A[0] 3 slots
after its load, so the program is accepted:

| Slot | PC | Instruction | Reads | Writes |
|---|---|---|---|---|
| 0 | 0 | `MOV(RELU) GRF_A[0], EVEN_BANK` | - | GRF_A[0] |
| 1 | 1 | `NOP 2` | - | - |
| 3 | 2 | `MOV EVEN_BANK, GRF_A[0]` | GRF_A[0] | - |
| 4 | 0 | `MOV(RELU) GRF_A[0], EVEN_BANK` | - | GRF_A[0] |
| 5 | 1 | `NOP 2` | - | - |
| 7 | 2 | `MOV EVEN_BANK, GRF_A[0]` | GRF_A[0] | - |
| 8 | 4 | `EXIT` | - | - |

- no finding

The guide's case 9 with every rule waived. Slot 2 is the held-over `NOP 1`
of [TOP-ISA-27], and slot 3 is EXIT, as in the guide's table (its slots 3
and 4):

| Slot | PC | Instruction | Reads | Writes |
|---|---|---|---|---|
| 0 | 0 | `MOV GRF_A[0], EVEN_BANK` | - | GRF_A[0] |
| 1 | 0 | `MOV GRF_A[0], EVEN_BANK` | - | GRF_A[0] |
| 2 | – | `NOP 1` (held over) | - | - |
| 3 | 3 | `EXIT` | - | - |

- finding: line 3: TOP-ISA-7: a JUMP right after the JUMP at PC 1

### The guide's broken-JUMP cases

- case 6: rejected: line 2: TOP-ISA-14: JUMP IMM0 = 0 at PC 1 (needs 1 to PC)
- case 7: rejected: line 3: TOP-ISA-14: JUMP IMM0 = 5 at PC 2 (needs 1 to PC)
- case 8: rejected: line 3: TOP-ISA-6: a JUMP inside the body of the loop at PC 4 (PC 0 to 3)
- case 9: rejected: line 3: TOP-ISA-7: a JUMP right after the JUMP at PC 1

## 2. Results: PASS

`.venv/bin/python -m pytest src/top/dv/unit --seed 1`: **56 passed** in
about 3.2 s, locally (Python 3.12.3, pytest 9.2.0, PyYAML 6.0.3). Also
passed with `--seed 7`, `99`, `2024` and `31337`, and with three random
seeds. Only `test_legality_exhaustive`, `test_control_ignored_fields` and
`test_asm_roundtrip` draw from the seed. The CI run is linked from the PR.

The test count is 56 because `test_rule_haz3_distance` runs once for each
*k* from 1 to 4, and `test_asm_errors` runs once for each of its 33 bad lines.

| Test | What it checks | IDs | Result |
|---|---|---|---|
| `test_isa_formats` | field ranges are the yaml's; unused bits are their complement | [TOP-ISA-1] | pass |
| `test_isa_codes` | opcodes and operand codes against the yaml and the guide's table; reserved values | [TOP-ISA-2] | pass |
| `test_legal_counts` | ADD 40, MUL 32, MAC 16, MAD 32, MOV 20, FILL 4, read from the guide's table | [TOP-ISA-22], [TOP-ARCH-7] | pass |
| `test_legality_exhaustive` | 131072 words against a second evaluator written in the test; random ignored bits | [TOP-ISA-2], [TOP-ISA-10], [TOP-ISA-23], [TOP-ARCH-1], [TOP-ARCH-7] | pass |
| `test_jump_legality_by_pc` | PC 0 to 31 × IMM0 0 to 255 | [TOP-ISA-14], [TOP-ISA-26] | pass |
| `test_control_ignored_fields` | NOP IMM1, EXIT IMMs and bits 27 to 19 never make a word illegal | [TOP-ISA-25], [TOP-ISA-1] | pass |
| `test_asm_guide_syntax` | every line of the guide's syntax block assembles and disassembles back | [TOP-ISA-1] | pass |
| `test_asm_guide_words` | 16 instruction-and-word pairs read from the guide (4 illegal, accepted only with `allow=illegal`) | [TOP-ISA-1], [TOP-ISA-2], [TOP-ISA-23] | pass |
| `test_asm_zero_fill` | every legal combination's ignored fields, from the yaml's ranges | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16] | pass |
| `test_asm_mac_src2` | `0xB3110000`; SRC2 = 1 in all 16 MACs | [TOP-ISA-1], [TOP-ISA-10] | pass |
| `test_asm_mad_index` | equal indices accepted, unequal rejected, a bank src1 puts *j* in SRC1# | [TOP-ISA-20] | pass |
| `test_asm_roundtrip` | 3000 random instructions and 200 JUMPs: text → word → text, word → text → word | [TOP-ISA-1] | pass |
| `test_asm_errors` (33) | each bad line rejected on line 4 with its check and rule, and nothing else | [TOP-ISA-2], [TOP-ISA-14] to [TOP-ISA-18], [TOP-ISA-21], [TOP-ISA-23], [TOP-ARCH-7] | pass |
| `test_asm_errors_length` | 32 words accepted, 33 rejected on the 33rd word's line | – | pass |
| `test_asm_raw_and_fields` | `.word` and `encode()` place exactly the bits; non-zero ignored fields are noted | [TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-25] | pass |
| `test_rule_haz3_distance` (×4) | 80 producer and consumer pairs at *k* = 1 to 4; a consumer of another entry is never rejected | [TOP-HAZ-3] | pass |
| `test_rule_haz4_exempt` | a MAC after any producer of its accumulator is accepted; as src0 or src1 it is rejected | [TOP-HAZ-4] | pass |
| `test_rule_haz3_paths` | back edge, fall-through, IMM1 = 0, `NOP 0`, the wrap, a short program that runs off its end | [TOP-HAZ-3], [TOP-ISA-4], [TOP-ISA-12], [TOP-ISA-13] | pass |
| `test_rule_jumps` | nested, after a JUMP, at a JUMP's target, IMM0 = 0, IMM0 > PC, PC 0 | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] | pass |
| `test_rule_guide_programs` | GEMV, ReLU (*n* = 1, 2, 5, 2048) accepted; cases 6 to 9 rejected and then accepted with the rule waived; theory cases A and B; the [TOP-ISA-2] worked program | [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] | pass |
| `test_rule_waivers` | each waiver lets exactly its own rule through, and the finding is still reported | [TOP-HAZ-3], [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] | pass |

## 3. The checks can fail

`asm_faults.py` puts one fault at a time into the source of `isa.py`,
`asm.py` or `spec_cases.py`, in memory only (the files on disk aren't
touched), and runs the whole suite at `--seed 1` with it. Each fault is one
kind of check broken on purpose. The last two break the expectation (what
the tests read from the spec), not the code. Every fault is caught; the
script exits 1 if one isn't.

no fault: 56 passed

| Fault | What it breaks | Tests that fail |
|---|---|---|
| `relu_bit` | R at bit 15 (ANEMOS's layout), not the yaml's 12 | `test_asm_guide_words`, `test_asm_raw_and_fields`, `test_asm_zero_fill`, `test_isa_formats` |
| `srf_twice` | one_read_per_srf not applied: ADD may read SRF_A twice | `test_asm_errors`, `test_legal_counts`, `test_legality_exhaustive` |
| `jump_range` | [TOP-ISA-14] off by one: IMM0 = PC taken as illegal | `test_asm_guide_syntax`, `test_asm_guide_words`, `test_asm_roundtrip`, `test_jump_legality_by_pc`, `test_legality_exhaustive`, `test_rule_guide_programs`, `test_rule_haz3_paths`, `test_rule_jumps`, `test_rule_waivers` |
| `mac_src2` | MAC's SRC2 written as 0 (ANEMOS's assembler), not GRF_B | `test_asm_guide_words`, `test_asm_mac_src2`, `test_asm_raw_and_fields`, `test_asm_zero_fill` |
| `bank_index` | a bank operand's index field written as 7, not 0 ([TOP-ISA-9]) | `test_asm_guide_syntax`, `test_asm_guide_words`, `test_asm_mac_src2`, `test_asm_raw_and_fields`, `test_asm_roundtrip`, `test_asm_zero_fill` |
| `mad_index` | MAD's index rule not checked ([TOP-ISA-20]) | `test_asm_errors`, `test_asm_mad_index` |
| `haz3_off` | [TOP-HAZ-3] distance 2, not 3 | `test_rule_guide_programs`, `test_rule_haz3_distance`, `test_rule_haz3_paths` |
| `haz4_gone` | the MAC accumulator counted as a source ([TOP-HAZ-4] lost) | `test_asm_raw_and_fields`, `test_rule_guide_programs`, `test_rule_haz4_exempt` |
| `nop0_zero` | NOP 0 counted as no slot ([TOP-ISA-12]) | `test_rule_haz3_paths` |
| `no_back_edge` | the loop's back edge not followed | `test_rule_haz3_paths` |
| `no_wrap` | the PC wrap from 31 to 0 not followed | `test_rule_haz3_paths` |
| `isa7_after` | [TOP-ISA-7]: a JUMP right after a JUMP not checked | `test_rule_guide_programs`, `test_rule_jumps`, `test_rule_waivers` |
| `waiver_leak` | any waiver waives every check | `test_rule_waivers` |
| `disasm_relu` | the disassembler drops (RELU) | `test_asm_guide_syntax`, `test_asm_guide_words`, `test_asm_roundtrip` |
| `expect_word` | broken expectation: bit 12 of every guide table word flipped | `test_asm_guide_words` |
| `expect_count` | broken expectation: MAC's count read as the paper's 14 | `test_legal_counts` |

One failure as pytest prints it, with the rerun line the conftest adds
(`.venv/bin/python src/top/dv/doc/asm_faults.py nop0_zero`):

```
_____________________________ test_rule_haz3_paths _____________________________
src/top/dv/unit/test_asm_rules.py:122: in test_rule_haz3_paths
    assert found(p + "NOP 0\nNOP 0\n" + c + "EXIT\n") == []
E   AssertionError: assert [('HAZ-3', 3)] == []
------------------------------------ rerun -------------------------------------
.venv/bin/python -m pytest src/top/dv/unit/test_asm_rules.py::test_rule_haz3_paths --seed 1
```

## Decisions

All are **[bankside]**, DV's own.

- **[TOP-ISA-6] and [TOP-ISA-7] are checked on the program text, and
  [TOP-HAZ-3] along the run.** The plan says the assembler checks what it
  can see in the program text. The two JUMP rules are written about
  positions in the text ("a JUMP's target", "inside another loop's body"),
  so they are checked there. [TOP-HAZ-3] counts slots, so it needs the run.
- **A JUMP with IMM1 = 0 has no loop body for [TOP-ISA-6]**, from
  [TOP-ISA-13] and the assertion's description in the guide's programming
  rules. So case 9 breaks [TOP-ISA-7] only. The guide's sentence "If a JUMP
  follows a JUMP, the first is inside the second's body" would make it break
  [TOP-ISA-6] too. Filed as spec gap #145. If the answer goes the other way,
  only `check_rules` and the expected rules of case 9 and one
  `test_rule_jumps` case change.
- **[TOP-ISA-7]'s target clause is applied as written**, also to a JUMP with
  IMM1 = 0 whose target is never reached. #145 asks about this too.
- **An out-of-range JUMP is one finding, `ISA-14`**, not also `illegal`, so
  each waiver covers one rule. `allow={"illegal"}` doesn't let it through.
- **A short program that runs off its end isn't rejected.** The trace stops
  there. Fetching a CRF entry that was never written is the model's
  unwritten-read report ([TOP-ARCH-9], #114), not an assembler rule.
- **The 33-line case of `test_asm_errors` is its own test,
  `test_asm_errors_length`**, because it needs a whole program and the other
  cases are one bad line each.

## Not verified

- The CI run's time is in the PR, not on this page.
- The plan's unit tests for #114, #115, #118 and #119 are not written yet.
  `spec_cases.py` holds only the readers the assembler's tests need.
- PyYAML in the opendv image: checked once with a throwaway cocotb test at
  opendv 0.1.6. `import yaml` gives PyYAML 6.0.3 (and NumPy 2.5.1) under
  Python 3.12.3. Nothing in bankside imports `isa.py` inside opendv yet (that
  is M4).

## Requirements

Each test's IDs are in the table in section 2. The unit testplan's
[Requirement coverage](../unit_testplan.md#requirement-coverage) maps every
top-level ID.
