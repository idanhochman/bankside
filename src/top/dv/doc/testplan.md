# The machine-readable system testplan and its check

Owner: DV. Task #120. This page shows that
[testplan.yaml](../testplan.yaml) maps every `[TOP-...]` ID of the spec to
its tests, and that [check_testplan.py](../check_testplan.py) fails when the
mapping is wrong: an ID missing, a test called written that doesn't exist, an
"uncovered" with no reason. The check runs in CI on every PR ("System
testplan check").

Results at commit `28ee9a9`.

## What the file holds

Per ID: the rule's short name, `checked_by` (the VER items of the
[README](../README.md)), `written` tests, `planned` tests and, where a part
of the rule has no test, `uncovered` with the reason. A test name says where
the test lives:

| Name | Is | Exists when |
|---|---|---|
| `unit/<file>::<function>` | a plain pytest test of the DV code (assembler, model, translator, masks, ANEMOS runner) | `src/top/dv/unit/<file>` has a top-level `def <function>` |
| `<target>:<test>` | a cocotb test, as opendv names it (`fp16_mul:test_ties`) | the target's `opendv.yaml` `dv.tests` matches a module in its tests folder holding an `@cocotb.test` function of that name |

A planned test is an RTL test of `top` not written yet. Each is described
once under `planned_tests`, with its milestone (M4 or M5), its VER items and
what it checks; the IDs refer to it by name. There is no RTL for `top` in
M3, so every `top:` test is planned.

The unit tests per ID are also stated the other way round in the
[unit testplan](../unit_testplan.md), one row per test with the IDs it
checks. The check keeps the two equal. Before this task they were two
hand-kept lists that had drifted apart: 26 tests named IDs in their row
that the coverage table didn't list, or the reverse. The yaml was built
from the union, and four rows gained the IDs only the old table had.

## Toy example: one ID through the check

[TOP-ISA-8], the PC wrap. Its entry:

```yaml
  TOP-ISA-8:
    rule: "PC wrap"
    checked_by: "VER-7"
    written:
      - unit/test_model_control.py::test_pc_wrap
    planned:
      - top:test_control
```

1. The spec defines `**[TOP-ISA-8]**` once (in the programmer's guide), so
   the entry must exist, and it does.
2. It has tests, so `checked_by` must name a VER item: `VER-7`, which the
   README defines once.
3. `unit/test_model_control.py::test_pc_wrap`: the file is parsed (Python's
   `ast`, nothing imported or run) and has `def test_pc_wrap`. Written.
4. The unit testplan's row for `test_pc_wrap` names `[TOP-ISA-8]` and no
   other ID; the yaml lists `test_pc_wrap` under TOP-ISA-8 and nowhere else.
   Equal.
5. `top:test_control` is under `planned_tests` (milestone M4), and opendv
   target `top` has no test of that name yet. Planned.
6. The README row is written from the entry, and must equal the one in the
   README:

   ```
   | [TOP-ISA-8] | PC wrap | VER-7 | 1 unit; planned: `top:test_control` (M4) |  |
   ```

Two of the faults below are on this entry. "A unit test listed under an ID
its unit_testplan.md row doesn't name" moves `test_pc_wrap` to [TOP-ISA-5],
and step 4 fails twice. "A nonexistent pytest test marked written" adds a
`test_pc_wrap_twice`, and step 3 fails.

## Coverage

`.venv/bin/python src/top/dv/check_testplan.py` at `28ee9a9`:

```
spec IDs defined: 84; testplan entries: 84
IDs with written tests: 74 (with written RTL tests: 6); with planned tests only: 7
  planned only: TOP-HIER-1, TOP-HIER-4, TOP-HIER-5, TOP-HIER-6, TOP-HIER-7, TOP-HIER-8, TOP-HIER-10
  no test, uncovered: 3: TOP-FP-7, TOP-HIER-2, TOP-HIER-9
IDs with planned tests, by milestone: M4: 80; M5: 8
IDs with an uncovered part besides their tests: 6: TOP-ARCH-3, TOP-ARCH-11, TOP-HIER-1, TOP-HIER-5, TOP-HIER-7, TOP-IF-13
tests named: 301 written, 135 planned; distinct unit tests: 100 of 113 in src/top/dv/unit (2 files local only: test_anemos_runner.py, test_vs_anemos.py); planned RTL tests: 26
cocotb tests found: 26 in 4 targets
module IDs cited: 13: CTRL-12, CTRL-13, CTRL-4, DP-15, DP-16, DP-4, DP-5, FMUL-1, FMUL-11, FMUL-2, FMUL-3, RF-1, RF-13
VER items defined: 17; cited: 17
relative links checked: 76
ok
```

- **Written: 74 IDs.** Each has at least one test that exists today. For
  68 of them these are unit tests of the DV code only, which check the
  model's or the assembler's side of the rule, not the RTL. The other 6
  ([TOP-FP-1], [TOP-FP-2], [TOP-FP-4], [TOP-FP-5], [TOP-FP-6],
  [TOP-HIER-3]) have the M2 `fp16_mul` and `fp16_add` RTL tests of VER-4
  as well (for [TOP-HIER-3], only those). 100 of the 113 unit tests are
  mapped to an ID. The 13 others check the DV code itself, or are [VER-2]
  itself; the unit testplan names them.
  Two files, `test_anemos_runner.py` and `test_vs_anemos.py`, need the
  ANEMOS build and run locally only. The README's table counts them per ID
  ("local only").
- **Planned only: 7 IDs**, the hierarchy rules that only the RTL can show
  (instances, `pcu_regfile`, the write and debug selects, `busy`'s OR, `top`
  as the unit).
- **Planned, by milestone.** 80 IDs have an M4 test and 8 an M5 test (the
  kernels, the random programs and ANEMOS on the RTL). The power-up test of
  VER-15 is `top:test_powerup`, M4.
- **No test, uncovered: 3 IDs.** [TOP-FP-7] (no port to observe),
  [TOP-HIER-2] (stage ownership: no program sees it at top; the `pcu_ctrl`
  and `pcu_datapath` unit testplans, M4) and [TOP-HIER-9] (where types live:
  design review).
- **Uncovered in part: 6 IDs.** They have tests, plus an `uncovered` line
  for the clause no simulation shows: the 300 MHz target, a falling-edge
  register that changes no port, the module prefixes, how the bypass is
  built, the debug tie-off, and breaking the first-reset host rule.

**The cocotb tests the check finds are opendv's.**
`.venv/bin/python src/top/dv/check_testplan.py --opendv` runs
`src/common/util/opendv tests --all` and compares the two, target by target.
At `28ee9a9` it prints
`opendv tests --all: 26 tests in 10 targets, compared` and passes. CI
doesn't use `--opendv`: the check runs before the image is pulled, and it
reads files only.

## The check can fail

`.venv/bin/python src/top/dv/doc/testplan_faults.py` at `28ee9a9`. It puts
14 faults, one at a time, into a temporary copy of the yaml and runs the
check on it with `--plan`; the real files are never changed. A fault counts
as caught when the check exits 1 with the FAIL line that names the fault.
Most faults also make the README table stale, since the table is written
from the yaml; that second line is expected.

```
unchanged plan: exit 0, ok
caught  an ID removed (TOP-ISA-5's entry deleted): exit 1, 4 FAIL line(s)
          FAIL testplan.yaml: TOP-ISA-5 is defined in the spec but has no entry
          FAIL testplan.yaml: TOP-ISA-5 doesn't list test_control_exit, whose unit_testplan.md row names TOP-ISA-5
          FAIL testplan.yaml: TOP-ISA-5 doesn't list test_exit_loop_cleared, whose unit_testplan.md row names TOP-ISA-5
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  an ID the spec doesn't define (TOP-ISA-99 added): exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-ISA-99 has an entry but is not defined in the spec
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a nonexistent pytest test marked written: exit 1, 3 FAIL line(s)
          FAIL testplan.yaml: TOP-ISA-8: written test unit/test_model_control.py::test_pc_wrap_twice: src/top/dv/unit/test_model_control.py defines no test_pc_wrap_twice
          FAIL testplan.yaml: TOP-ISA-8 lists test_pc_wrap_twice, whose unit_testplan.md row doesn't name TOP-ISA-8
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a nonexistent cocotb test marked written: exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-FP-2: written test fp16_mul:test_tie: opendv target fp16_mul has no test test_tie
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a planned RTL test marked written: exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-FP-2: written test top:test_control: opendv target top has no test test_control
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  an "uncovered" entry with an empty reason (TOP-FP-7): exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-FP-7: uncovered needs a reason (a non-empty string), got ''
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  an "uncovered" entry with no reason at all (TOP-FP-7: `uncovered:`): exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-FP-7: uncovered needs a reason (a non-empty string), got None
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  an ID with no test and no uncovered line (TOP-HIER-9): exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-HIER-9 has no test, written or planned, and no uncovered reason
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a planned test that already exists: exit 1, 2 FAIL line(s)
          FAIL planned_tests: fp16_mul:test_ties exists already; list it as written
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a planned test with no milestone of M4 or M5: exit 1, 2 FAIL line(s)
          FAIL planned_tests: top:test_powerup has no milestone in ('M4', 'M5')
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a planned test not described under planned_tests: exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-ARCH-10: planned test top:test_controls is not under planned_tests
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  a unit test listed under an ID its unit_testplan.md row doesn't name: exit 1, 3 FAIL line(s)
          FAIL testplan.yaml: TOP-ISA-8 doesn't list test_pc_wrap, whose unit_testplan.md row names TOP-ISA-8
          FAIL testplan.yaml: TOP-ISA-5 lists test_pc_wrap, whose unit_testplan.md row doesn't name TOP-ISA-5
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  an entry with tests whose checked_by names no VER item (TOP-ISA-8): exit 1, 2 FAIL line(s)
          FAIL testplan.yaml: TOP-ISA-8 has tests but checked_by names no VER item
          FAIL README: the coverage table is stale; run check_testplan.py --write
caught  the README table stale (a rule renamed in the yaml only): exit 1, 1 FAIL line(s)
          FAIL README: the coverage table is stale; run check_testplan.py --write
every fault caught
```

The script also runs the unchanged plan first, which must pass, so a check
that fails on everything would not count as catching anything.

## Not checked

- A planned test's name is only a name until its task writes it. The check
  makes sure it doesn't exist yet. When it does exist, the check fails until
  the entry moves it to `written`.
- Whether a written test really checks the rule its ID names is review's job.
  The check confirms the test exists, and for unit tests that the unit
  testplan's row claims the same ID.
- The cocotb test lookup mirrors opendv's rules for `dv.tests` (module
  globs, entries with settings and names). `--opendv` confirms it against
  opendv itself, locally.
