#!/usr/bin/env python3
"""Check the system testplan (testplan.yaml and README.md) against the spec
and the tests.

testplan.yaml, the machine-readable testplan (#120):
- every requirement ID the spec defines (**[TOP-...]** in src/top/doc/*.md)
  has exactly one entry, and there is no entry for an ID the spec doesn't
  define;
- each entry has a test, written or planned, or an "uncovered" reason (a
  non-empty string); an entry with tests names a VER item in `checked_by`;
- every written test exists: `unit/<file>::<function>` is a top-level
  `def test_...` in src/top/dv/unit/<file>; `<target>:<test>` is a cocotb test
  of that opendv target, found the way opendv finds it (the target's
  opendv.yaml, its `dv.tests` entries, the @cocotb.test functions of the
  modules they match);
- every planned test is described under `planned_tests`, with milestone M4
  or M5, and doesn't exist yet (if it does, it is written); every entry of
  `planned_tests` is used;
- the unit tests listed under an ID are exactly those whose row in
  unit_testplan.md's per-test tables names that ID, and every unit test in
  the code has a row there.

README.md:
- the "Requirement coverage" table is the one this script writes from
  testplan.yaml (--write rewrites it);
- every [TOP-...] the README cites is defined in the spec;
- every module ID the README cites ([CTRL-n], [DP-n], [FMUL-n], ...) is
  defined exactly once in that module's merged doc (src/*/doc/*.md);
- every VER-n is defined (**[VER-n]**) exactly once in the README, and every
  VER-n the README, the spec, the yaml or testplan.yaml cites is defined;
- every relative link and anchor in the README resolves.

Run from the repo root:
    .venv/bin/python src/top/dv/check_testplan.py            # check
    .venv/bin/python src/top/dv/check_testplan.py --write    # rewrite the README table, then check
    .venv/bin/python src/top/dv/check_testplan.py --opendv   # also compare the cocotb tests found
                                                             # with `opendv tests --all` (needs the image)
    .venv/bin/python src/top/dv/doc/testplan_faults.py       # faults put in on purpose, each caught
Exits non-zero on any failure. Needs PyYAML (requirements-dev.txt).
"""
import argparse
import ast
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("check_testplan.py needs PyYAML: pip install -r requirements-dev.txt")

DV = Path(__file__).resolve().parent
TOP = DV.parent
SRC = TOP.parent
REPO = SRC.parent
DOC = TOP / "doc"
README = DV / "README.md"
PLAN = DV / "testplan.yaml"
UNIT_PLAN = DV / "unit_testplan.md"
UNIT = DV / "unit"
ID = r"TOP-[A-Z]+-\d+"
VER = r"VER-\d+"
MILESTONES = ("M4", "M5")
BEGIN = ("<!-- Generated from testplan.yaml by check_testplan.py --write. "
         "Edit testplan.yaml, not this table. -->")
END = "<!-- End of the generated table. -->"

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
    return cond


def key(i):
    _, area, n = i.split("-")
    return (area, int(n))


ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--write", action="store_true",
                help="rewrite README.md's coverage table from testplan.yaml")
ap.add_argument("--opendv", action="store_true",
                help="compare the cocotb tests found with `opendv tests --all`")
ap.add_argument("--plan", type=Path, default=PLAN,
                help="another testplan file to check (doc/testplan_faults.py puts faults in a copy)")
args = ap.parse_args()
if args.write and args.plan.resolve() != PLAN:
    ap.error("--write writes the README from testplan.yaml only, not from --plan")
PLAN = args.plan.resolve()


# ---------------------------------------------------------------- the spec
spec_docs = sorted(DOC.glob("*.md"))
defined = {}
for p in spec_docs:
    for m in re.finditer(rf"\*\*\[({ID})\]\*\*", p.read_text()):
        defined.setdefault(m.group(1), []).append(p.name)
for i, where in defined.items():
    check(len(where) == 1, f"spec: {i} defined {len(where)} times ({where})")


# ---------------------------------------------------------- the unit tests
def unit_tests():
    """{file name: set of top-level test functions}, and the files marked
    `anemos` (local only: they skip themselves without the ANEMOS build)."""
    out, local = {}, set()
    for p in sorted(UNIT.glob("test_*.py")):
        tree = ast.parse(p.read_text(), str(p))
        out[p.name] = set()
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and n.name.startswith("test_"):
                out[p.name].add(n.name)
            if isinstance(n, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets) \
                    and "anemos" in ast.unparse(n.value):
                local.add(p.name)
    return out, local


UNIT_DEFS, UNIT_LOCAL = unit_tests()


# -------------------------------------------------------- the cocotb tests
def cocotb_funcs(path):
    """The @cocotb.test functions of one test module."""
    names = set()
    for n in ast.parse(path.read_text(), str(path)).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                "cocotb.test" in ast.unparse(d) for d in n.decorator_list):
            names.add(n.name)
    return names


def cocotb_tests():
    """{target name: set of test names}, as opendv names them: the targets of
    the root opendv.yaml, each with its own opendv.yaml."""
    root = yaml.safe_load((REPO / "opendv.yaml").read_text())
    out = {}
    for t in root.get("targets", []):
        tdir = REPO / t
        cfg = yaml.safe_load((tdir / "opendv.yaml").read_text()) or {}
        name = cfg.get("name", tdir.name)
        dv = cfg.get("dv") or {}
        tests_dir = tdir / dv.get("dir", "dv") / "tests"
        modules = {p.stem: cocotb_funcs(p) for p in sorted(tests_dir.glob("test_*.py"))}
        funcs = set().union(*modules.values()) if modules else set()
        entries = dv.get("tests", ["test_*"])
        listed = {k for e in entries if isinstance(e, dict) for k in e}
        names = set()
        for e in entries:
            if isinstance(e, str):
                for stem, fs in modules.items():
                    if fnmatch.fnmatchcase(stem, e):
                        names |= fs - listed
            else:
                for f, opts in e.items():
                    if check(f in funcs, f"{t}/opendv.yaml: dv.tests names {f}, "
                                         "which no test module defines"):
                        names.add((opts or {}).get("name", f))
        out[name] = names
    return out


COCOTB = cocotb_tests()


def test_exists(t):
    """None if the test exists, else why not (also for a malformed name)."""
    m = re.fullmatch(r"unit/(test_\w+\.py)::(test_\w+)", t)
    if m:
        f, fn = m.groups()
        if f not in UNIT_DEFS:
            return f"no file src/top/dv/unit/{f}"
        if fn not in UNIT_DEFS[f]:
            return f"src/top/dv/unit/{f} defines no {fn}"
        return None
    m = re.fullmatch(r"(\w+):(test_\w+)", t)
    if m:
        tgt, name = m.groups()
        if tgt not in COCOTB:
            return f"no opendv target {tgt}"
        if name not in COCOTB[tgt]:
            return f"opendv target {tgt} has no test {name}"
        return None
    return "not a test name (unit/<file>::<function> or <target>:<test>)"


# ------------------------------------------------------- the testplan file
plan = yaml.safe_load(PLAN.read_text())
reqs = plan.get("requirements") or {}
planned_tests = plan.get("planned_tests") or {}

for name, d in planned_tests.items():
    check(isinstance(d, dict) and d.get("milestone") in MILESTONES,
          f"planned_tests: {name} has no milestone in {MILESTONES}")
    check(test_exists(name) is not None,
          f"planned_tests: {name} exists already; list it as written")
    check(isinstance(d, dict) and d.get("ver") and isinstance(d.get("what"), str)
          and d["what"].strip(), f"planned_tests: {name} needs `ver` and `what`")

for i in sorted(set(defined) - set(reqs), key=key):
    check(False, f"testplan.yaml: {i} is defined in the spec but has no entry")
for i in sorted(set(reqs) - set(defined), key=lambda s: str(s)):
    check(False, f"testplan.yaml: {i} has an entry but is not defined in the spec")

FIELDS = {"rule", "checked_by", "written", "planned", "uncovered", "note"}
used_planned = set()
yaml_unit = {}            # test name -> set of IDs listing it
n_written = n_planned = 0
for i, e in reqs.items():
    if not check(isinstance(e, dict), f"testplan.yaml: {i} is not a mapping"):
        continue
    check(not set(e) - FIELDS, f"testplan.yaml: {i} has unknown keys {sorted(set(e) - FIELDS)}")
    check(isinstance(e.get("rule"), str) and e["rule"].strip(), f"testplan.yaml: {i} has no rule")
    written = e.get("written") or []
    planned = e.get("planned") or []
    check(isinstance(written, list) and isinstance(planned, list),
          f"testplan.yaml: {i}: written and planned must be lists")
    if "uncovered" in e:
        u = e["uncovered"]
        check(isinstance(u, str) and u.strip(),
              f"testplan.yaml: {i}: uncovered needs a reason (a non-empty string), got {u!r}")
    if not written and not planned:
        check("uncovered" in e, f"testplan.yaml: {i} has no test, written or planned, "
                                "and no uncovered reason")
    else:
        check(re.search(VER, str(e.get("checked_by", ""))),
              f"testplan.yaml: {i} has tests but checked_by names no VER item")
    for t in written:
        why = test_exists(str(t))
        check(why is None, f"testplan.yaml: {i}: written test {t}: {why}")
        if str(t).startswith("unit/"):
            yaml_unit.setdefault(str(t).split("::")[1], set()).add(i)
    for t in planned:
        check(t in planned_tests, f"testplan.yaml: {i}: planned test {t} is not under planned_tests")
        used_planned.add(t)
    check(len(set(map(str, written))) == len(written) and len(set(planned)) == len(planned),
          f"testplan.yaml: {i} lists a test twice")
    n_written += len(written)
    n_planned += len(planned)
for name in sorted(set(planned_tests) - used_planned):
    check(False, f"planned_tests: {name} is planned for no requirement")


# ---------------------------------------- unit_testplan.md's per-test rows
uplan = UNIT_PLAN.read_text().split("\n## Requirement coverage")[0]
rows_ids = {}
for line in uplan.splitlines():
    m = re.match(r"^\| `(test_\w+)` \|.*\| ([^|]*) \|$", line)
    if m:
        check(m.group(1) not in rows_ids, f"unit_testplan.md: {m.group(1)} has two rows")
        rows_ids[m.group(1)] = set(re.findall(rf"\[({ID})\]", m.group(2)))
all_unit = {fn for fs in UNIT_DEFS.values() for fn in fs}
for fn in sorted(all_unit - set(rows_ids)):
    check(False, f"unit_testplan.md: no row for {fn}, which src/top/dv/unit defines")
for fn in sorted(set(rows_ids) - all_unit):
    check(False, f"unit_testplan.md: a row for {fn}, which src/top/dv/unit doesn't define")
for fn in sorted(set(rows_ids) | set(yaml_unit)):
    a, b = rows_ids.get(fn, set()), yaml_unit.get(fn, set())
    for i in sorted(a - b, key=key):
        check(False, f"testplan.yaml: {i} doesn't list {fn}, whose unit_testplan.md row names {i}")
    for i in sorted(b - a, key=key):
        check(False, f"testplan.yaml: {i} lists {fn}, whose unit_testplan.md row doesn't name {i}")


# ------------------------------------------------- the README's coverage table
def cell(s):
    return " ".join(str(s).split()).replace("|", "\\|")


def render():
    out = [BEGIN, "",
           "| ID | Rule | Checked by | Tests | Uncovered, notes |",
           "|---|---|---|---|---|"]
    for i, e in reqs.items():              # the file's order: the spec's areas
        if not isinstance(e, dict):
            continue
        written = [str(t) for t in e.get("written") or []]
        unit = [t for t in written if t.startswith("unit/")]
        rtl = [t for t in written if not t.startswith("unit/")]
        parts = []
        if unit:
            local = sum(t.split("::")[0][5:] in UNIT_LOCAL for t in unit)
            parts.append(f"{len(unit)} unit" + (f" ({local} local only)" if local else ""))
        if rtl:
            parts.append("written: " + ", ".join(f"`{t}`" for t in rtl))
        if e.get("planned"):
            parts.append("planned: " + ", ".join(
                f"`{t}` ({planned_tests.get(t, {}).get('milestone', '?')})"
                for t in e["planned"]))
        un = []
        if e.get("uncovered"):
            un.append("uncovered: " + str(e["uncovered"]))
        if e.get("note"):
            un.append(str(e["note"]))
        out.append(f"| [{i}] | {cell(e.get('rule', ''))} | {cell(e.get('checked_by', '–'))} "
                   f"| {cell('; '.join(parts) or 'none')} | {cell(' '.join(un))} |")
    out += ["", END]
    return "\n".join(out)


text = README.read_text()
block = re.search(re.escape(BEGIN) + r".*?" + re.escape(END), text, re.S)
if check(block, "README: no generated coverage table (its begin and end comments)"):
    table = render()
    if args.write and block.group(0) != table:
        text = text[:block.start()] + table + text[block.end():]
        README.write_text(text)
        print("README.md: coverage table rewritten")
    check(block.group(0) == table or args.write,
          "README: the coverage table is stale; run check_testplan.py --write")

# Every TOP ID cited in the README exists.
for i in sorted(set(re.findall(rf"\[({ID})\]", text)) - set(defined), key=key):
    check(False, f"README: cites {i}, which the spec doesn't define")

# Module IDs (one-part prefix, e.g. CTRL-4, DP-16, FMUL-2): every one the
# README cites is defined once in some module doc other than top's.
MOD = r"(?!VER-)[A-Z]+-\d+"
mod_defined = {}
for p in sorted(SRC.glob("*/doc/*.md")):
    if p.parent == DOC:
        continue
    for m in re.finditer(rf"\*\*\[({MOD})\]\*\*", p.read_text()):
        mod_defined.setdefault(m.group(1), []).append(str(p.relative_to(SRC)))
mod_cited = set(re.findall(rf"\[({MOD})\]", text))
for i in sorted(mod_cited):
    where = mod_defined.get(i, [])
    check(len(where) == 1,
          f"README: cites {i}, defined {len(where)} times in the module docs {where}")

# VER items: defined once here; every citation (README, spec, yaml) defined.
ver_defs = re.findall(rf"\*\*\[({VER})\]", text)
for v in sorted(set(ver_defs)):
    check(ver_defs.count(v) == 1, f"README: {v} defined {ver_defs.count(v)} times")
cited = set(re.findall(rf"\b({VER})\b", text)) | set(re.findall(rf"\b({VER})\b", PLAN.read_text()))
for p in spec_docs + [DOC / "bankside_isa.yaml"]:
    cited |= set(re.findall(rf"\b({VER})\b", p.read_text()))
for v in sorted(cited - set(ver_defs), key=lambda s: int(s.split("-")[1])):
    check(False, f"{v} is cited but not defined in the README")


# Links and anchors (GitHub heading slugs, as check_isa.py computes them).
def slugs(path):
    out = set()
    for h in re.findall(r"^#+ (.*)$", path.read_text(), re.M):
        out.add(re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-"))
    return out


links = 0
for target in re.findall(r"\]\(([^)]+)\)", text):
    if re.match(r"https?:", target):
        continue
    file, _, anchor = target.partition("#")
    dest = (README.parent / file).resolve() if file else README
    check(dest.exists(), f"link: {target} missing")
    if anchor and dest.exists() and dest.suffix == ".md":
        check(anchor in slugs(dest), f"link: anchor {target} not found")
    links += 1


# ------------------------------------------- optional: opendv's own list
if args.opendv:
    r = subprocess.run([str(SRC / "common" / "util" / "opendv"), "tests", "--all"],
                       cwd=REPO, capture_output=True, text=True)
    check(r.returncode == 0, f"opendv tests --all failed: {r.stderr.strip()[-300:]}")
    theirs, cur = {}, None
    for line in r.stdout.splitlines():
        m = re.match(r"^(\S+)(?::| +\(\d+ tests?\))", line)
        if m:
            cur = m.group(1)
            theirs[cur] = set()
        elif cur and re.match(r"^  test_\w+", line):
            theirs[cur].add(line.split()[0])
    for tgt in sorted(set(theirs) | set(COCOTB)):
        check(theirs.get(tgt, set()) == COCOTB.get(tgt, set()),
              f"opendv: target {tgt}: opendv lists {sorted(theirs.get(tgt, set()))}, "
              f"this script found {sorted(COCOTB.get(tgt, set()))}")
    print(f"opendv tests --all: {sum(map(len, theirs.values()))} tests in "
          f"{len(theirs)} targets, compared")


# ----------------------------------------------------------------- summary
def ids_with(pred):
    return sorted((i for i, e in reqs.items() if isinstance(e, dict) and pred(e)), key=key)


has_w = ids_with(lambda e: e.get("written"))
only_p = ids_with(lambda e: not e.get("written") and e.get("planned"))
none = ids_with(lambda e: not e.get("written") and not e.get("planned"))
part = ids_with(lambda e: e.get("uncovered") and (e.get("written") or e.get("planned")))
by_ms = {}
for i, e in reqs.items():
    if isinstance(e, dict):
        for t in e.get("planned") or []:
            by_ms.setdefault(planned_tests.get(t, {}).get("milestone", "?"), set()).add(i)
rtl_written = ids_with(lambda e: any(not str(t).startswith("unit/") for t in e.get("written") or []))
n_unit = len({t for e in reqs.values() if isinstance(e, dict)
              for t in e.get("written") or [] if str(t).startswith("unit/")})

print(f"spec IDs defined: {len(defined)}; testplan entries: {len(reqs)}")
print(f"IDs with written tests: {len(has_w)} (with written RTL tests: {len(rtl_written)}); "
      f"with planned tests only: {len(only_p)}")
print(f"  planned only: {', '.join(only_p)}")
print(f"  no test, uncovered: {len(none)}: {', '.join(none)}")
print("IDs with planned tests, by milestone: "
      + "; ".join(f"{ms}: {len(s)}" for ms, s in sorted(by_ms.items())))
print(f"IDs with an uncovered part besides their tests: {len(part)}: {', '.join(part)}")
print(f"tests named: {n_written} written, {n_planned} planned; distinct unit tests: {n_unit} "
      f"of {len(all_unit)} in src/top/dv/unit ({len(UNIT_LOCAL)} files local only: "
      f"{', '.join(sorted(UNIT_LOCAL))}); planned RTL tests: {len(planned_tests)}")
print(f"cocotb tests found: {sum(map(len, COCOTB.values()))} in "
      f"{sum(1 for v in COCOTB.values() if v)} targets")
print(f"module IDs cited: {len(mod_cited)}: {', '.join(sorted(mod_cited))}")
print(f"VER items defined: {len(set(ver_defs))}; cited: {len(cited)}")
print(f"relative links checked: {links}")
for f in fails:
    print("FAIL", f)
print("ok" if not fails else f"{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
