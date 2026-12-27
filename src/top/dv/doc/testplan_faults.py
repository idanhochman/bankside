#!/usr/bin/env python3
"""Faults put into a copy of testplan.yaml on purpose: check_testplan.py must
fail on each, with the message that names it (#120; review page
testplan.md). The real files are never changed: each fault is a text edit of
a temporary copy, passed with --plan.

Run from the repo root: .venv/bin/python src/top/dv/doc/testplan_faults.py
Exits non-zero if a fault is missed, or if the unchanged plan doesn't pass.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

DV = Path(__file__).resolve().parents[1]
CHECK = DV / "check_testplan.py"
PLAN = (DV / "testplan.yaml").read_text()


def entry(i):
    """The text of one requirement's entry, up to the next one."""
    start = PLAN.index(f"\n  {i}:\n") + 1
    end = PLAN.find("\n  TOP-", start + 1)
    return PLAN[start:end + 1]


def sub(old, new, count=1):
    assert PLAN.count(old) >= 1, old
    return PLAN.replace(old, new, count)


FAULTS = [
    ("an ID removed (TOP-ISA-5's entry deleted)",
     sub(entry("TOP-ISA-5"), ""),
     "TOP-ISA-5 is defined in the spec but has no entry"),
    ("an ID the spec doesn't define (TOP-ISA-99 added)",
     sub("requirements:\n", "requirements:\n  TOP-ISA-99:\n    rule: \"x\"\n"
         "    uncovered: \"x\"\n"),
     "TOP-ISA-99 has an entry but is not defined in the spec"),
    ("a nonexistent pytest test marked written",
     sub("      - unit/test_model_control.py::test_pc_wrap\n",
         "      - unit/test_model_control.py::test_pc_wrap\n"
         "      - unit/test_model_control.py::test_pc_wrap_twice\n"),
     "written test unit/test_model_control.py::test_pc_wrap_twice: "
     "src/top/dv/unit/test_model_control.py defines no test_pc_wrap_twice"),
    ("a nonexistent cocotb test marked written",
     sub("      - fp16_mul:test_ties\n", "      - fp16_mul:test_tie\n"),
     "written test fp16_mul:test_tie: opendv target fp16_mul has no test test_tie"),
    ("a planned RTL test marked written",
     sub("      - fp16_mul:test_ties\n", "      - top:test_control\n"),
     "written test top:test_control: opendv target top has no test test_control"),
    ("an \"uncovered\" entry with an empty reason (TOP-FP-7)",
     sub('uncovered: "there is no port to observe, so nothing to test in v1"',
         'uncovered: ""'),
     "TOP-FP-7: uncovered needs a reason (a non-empty string), got ''"),
    ("an \"uncovered\" entry with no reason at all (TOP-FP-7: `uncovered:`)",
     sub('uncovered: "there is no port to observe, so nothing to test in v1"',
         'uncovered:'),
     "TOP-FP-7: uncovered needs a reason (a non-empty string), got None"),
    ("an ID with no test and no uncovered line (TOP-HIER-9)",
     sub('    uncovered: "a rule on where types live, with no behaviour to simulate; '
         'checked in design review"\n', ""),
     "TOP-HIER-9 has no test, written or planned, and no uncovered reason"),
    ("a planned test that already exists",
     sub("planned_tests:\n", "planned_tests:\n  fp16_mul:test_ties: "
         "{milestone: M4, ver: [VER-4], what: \"x\"}\n").replace(
         "      - top:test_fp_classes\n",
         "      - top:test_fp_classes\n      - fp16_mul:test_ties\n", 1),
     "planned_tests: fp16_mul:test_ties exists already; list it as written"),
    ("a planned test with no milestone of M4 or M5",
     sub("top:test_powerup:          {milestone: M4,",
         "top:test_powerup:          {milestone: M3,"),
     "planned_tests: top:test_powerup has no milestone in ('M4', 'M5')"),
    ("a planned test not described under planned_tests",
     sub("      - top:test_control\n", "      - top:test_controls\n"),
     "planned test top:test_controls is not under planned_tests"),
    ("a unit test listed under an ID its unit_testplan.md row doesn't name",
     sub("      - unit/test_model_control.py::test_pc_wrap\n", "").replace(
         "      - unit/test_model_control.py::test_control_exit\n",
         "      - unit/test_model_control.py::test_control_exit\n"
         "      - unit/test_model_control.py::test_pc_wrap\n", 1),
     "TOP-ISA-5 lists test_pc_wrap, whose unit_testplan.md row doesn't name TOP-ISA-5"),
    ("an entry with tests whose checked_by names no VER item (TOP-ISA-8)",
     sub(entry("TOP-ISA-8"), entry("TOP-ISA-8").replace('checked_by: "VER-7"',
                                                        'checked_by: "control tests"')),
     "TOP-ISA-8 has tests but checked_by names no VER item"),
    ("the README table stale (a rule renamed in the yaml only)",
     sub('rule: "PC wrap"', 'rule: "PC wraps from 31 to 0"'),
     "the coverage table is stale; run check_testplan.py --write"),
]


def run(text):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "testplan.yaml"
        p.write_text(text)
        r = subprocess.run([sys.executable, str(CHECK), "--plan", str(p)],
                           capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


rc, out = run(PLAN)
print(f"unchanged plan: exit {rc}, {'ok' if rc == 0 else 'FAILED'}")
missed = rc != 0
for name, text, want in FAULTS:
    assert text != PLAN, name
    rc, out = run(text)
    fails = [l for l in out.splitlines() if l.startswith("FAIL")]
    caught = rc == 1 and any(want in l for l in fails)
    missed |= not caught
    print(f"{'caught' if caught else 'MISSED'}  {name}: exit {rc}, {len(fails)} FAIL line(s)")
    for line in fails:
        print(f"          {line}")
print("every fault caught" if not missed else "a fault was missed")
sys.exit(1 if missed else 0)
