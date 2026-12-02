"""The fp16_add spec's tables, read from the spec's own text. Owner: DV.

- `worked_cases()`: the 49 rows of "Worked cases" in src/fp16_add/doc/README.md,
  with their exact-sum, `s` and NumPy columns.
- `double_rounding_rows()`: D1 to D6 of "NumPy as a reference: double
  rounding", with their exact-sum, float32, `s` and "through 12 bits" columns.
- `check_counts()`: the counts that src/fp16_add/doc/examples/fadd_check.out
  prints for C1 to C7.

Read at run time from the spec, not copied, so a test always applies the
cases the merged spec states. Nothing here imports the spec's scripts.
"""
import os
import re
from fractions import Fraction

from spec_md import section, table_rows

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.normpath(os.path.join(HERE, "..", "..", "doc", "README.md"))
CHECK_OUT = os.path.normpath(os.path.join(HERE, "..", "..", "doc", "examples",
                                          "fadd_check.out"))
N_WORKED = 49
N_DR = 6


def exact_value(cell):
    """A value cell as the spec writes it (`k·2^e`, `2^e`, `k`, with − for
    minus), as a Fraction; None for "–", "exact" or anything else."""
    c = cell.strip().strip("`").replace("−", "-")
    m = re.fullmatch(r"(-?)(\d+)?(?:·?2\^(-?\d+))?", c)
    if not c or not m or (m.group(2) is None and m.group(3) is None):
        return None
    v = Fraction(int(m.group(2))) if m.group(2) else Fraction(1)
    if m.group(3):
        v *= Fraction(2) ** int(m.group(3))
    return -v if m.group(1) else v


class WorkedCase:
    def __init__(self, num, a, b, exact, s, numpy_bits, what):
        self.num, self.a, self.b, self.exact, self.s = num, a, b, exact, s
        self.numpy_bits, self.what = numpy_bits, what

    def __repr__(self):
        return f"#{self.num} 0x{self.a:04X} + 0x{self.b:04X} -> 0x{self.s:04X}"


def worked_cases(path=SPEC):
    """| # | a | b | Values | Exact sum | s | Rule | NumPy | ANEMOS |."""
    rows = []
    for c in table_rows(section(path, "### Worked cases"), 9):
        rows.append(WorkedCase(int(c[0]), int(c[1], 16), int(c[2], 16),
                               exact_value(c[4]), int(c[5], 16), int(c[7], 16), c[6]))
    if [r.num for r in rows] != list(range(1, N_WORKED + 1)):
        raise ValueError(f"{path}: expected worked cases #1 to #{N_WORKED}, "
                         f"found {[r.num for r in rows]}")
    return rows


class DRow:
    def __init__(self, name, a, b, exact, f32, s, through12):
        self.name, self.a, self.b, self.exact = name, a, b, exact
        self.f32, self.s, self.through12 = f32, s, through12   # f32 None: "exact"

    def __repr__(self):
        return f"{self.name} 0x{self.a:04X} + 0x{self.b:04X} -> 0x{self.s:04X}"


def double_rounding_rows(path=SPEC):
    """| # | a | b | Exact sum | float32 sum | s | Through 12 bits | What |."""
    rows = []
    text = section(path, "### NumPy as a reference: double rounding")
    for c in table_rows(text, 8, first=r"D\d+"):
        f32 = None if c[4].strip() == "exact" else exact_value(c[4])
        if f32 is None and c[4].strip() != "exact":
            raise ValueError(f"{c[0]}: float32 column {c[4]!r} unparsed")
        rows.append(DRow(c[0], int(c[1], 16), int(c[2], 16), exact_value(c[3]), f32,
                         int(c[5], 16), int(c[6], 16)))
    if [r.name for r in rows] != [f"D{i}" for i in range(1, N_DR + 1)]:
        raise ValueError(f"{path}: expected D1 to D{N_DR}, found {[r.name for r in rows]}")
    return rows


def check_counts(path=CHECK_OUT):
    """{'C1': {'pairs': n, 'classes': {name: n}, 'inexact32': n}, ..., 'C7': ...,
    'C5': {'ties': n, 'up': n, 'down': n}}."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"ok\s+(C[1-7]) .*?: (\d+) pairs; results: (.*)$", line)
            if m:
                classes = {}
                for part in m.group(3).strip().split(", "):
                    name, n = part.rsplit(" ", 1)
                    classes[name] = int(n)
                out.setdefault(m.group(1), {}).update(pairs=int(m.group(2)),
                                                      classes=classes)
                continue
            m = re.match(r"ok\s+(C[1-7]): (\d+) pairs with an inexact float32 sum", line)
            if m:
                out.setdefault(m.group(1), {})["inexact32"] = int(m.group(2))
                continue
            m = re.match(r"ok\s+C5 .*?: (\d+) ties, (\d+) round up .*?, (\d+) round down",
                         line)
            if m:
                out["C5"] = {"ties": int(m.group(1)), "up": int(m.group(2)),
                             "down": int(m.group(3))}
    for name in ("C1", "C2", "C3", "C4", "C6", "C7"):
        if not {"pairs", "classes", "inexact32"} <= set(out.get(name, {})):
            raise ValueError(f"{path}: no full counts for {name}")
    if "C5" not in out:
        raise ValueError(f"{path}: no counts for C5")
    return out
