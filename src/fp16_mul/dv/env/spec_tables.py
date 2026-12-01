"""The spec's tables, read from the spec's own text. Owner: DV.

- `worked_cases()`: the 43 rows of "Worked cases" in src/fp16_mul/doc/README.md,
  with their `p` and NumPy columns.
- `check_counts()`: the pair counts and result-class counts that
  src/fp16_mul/doc/examples/fmul_check.out prints for C1 to C5.

Read at run time from the spec, not copied, so a test always applies the
cases the merged spec states. Nothing here imports the spec's scripts.
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.normpath(os.path.join(HERE, "..", "..", "doc", "README.md"))
CHECK_OUT = os.path.normpath(os.path.join(HERE, "..", "..", "doc", "examples",
                                          "fmul_check.out"))
N_WORKED = 43


class WorkedCase:
    def __init__(self, num, a, b, p, numpy_bits, what):
        self.num, self.a, self.b, self.p = num, a, b, p
        self.numpy_bits, self.what = numpy_bits, what

    def __repr__(self):
        return f"#{self.num} 0x{self.a:04X} x 0x{self.b:04X} -> 0x{self.p:04X}"


def worked_cases(path=SPEC):
    """The worked-case table: | # | a | b | Values | Exact | p | Rule | NumPy | ANEMOS |."""
    rows = []
    with open(path, encoding="utf-8") as f:
        text = f.read()
    section = text.split("### Worked cases", 1)[1].split("\n### ", 1)[0]
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 9 or not cells[0].isdigit():
            continue
        num = int(cells[0])
        a, b, p, np_bits = (int(cells[i], 16) for i in (1, 2, 5, 7))
        rows.append(WorkedCase(num, a, b, p, np_bits, cells[6]))
    if [r.num for r in rows] != list(range(1, N_WORKED + 1)):
        raise ValueError(f"{path}: expected worked cases #1 to #{N_WORKED}, "
                         f"found {[r.num for r in rows]}")
    return rows


def check_counts(path=CHECK_OUT):
    """{'C1': {'pairs': n, 'classes': {name: n}, 'ties': n}, ..., 'C5': {...}}."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"ok\s+(C[1-4]) .*?: (\d+) pairs; results: (.*); exact ties (\d+)",
                         line)
            if m:
                classes = {}
                for part in m.group(3).split(", "):
                    name, n = part.rsplit(" ", 1)
                    classes[name] = int(n)
                out[m.group(1)] = {"pairs": int(m.group(2)), "classes": classes,
                                   "ties": int(m.group(4))}
                continue
            m = re.match(r"ok\s+C5 .*?: (\d+) ties, (\d+) round up .*?, (\d+) round down",
                         line)
            if m:
                out["C5"] = {"ties": int(m.group(1)), "odd_below": int(m.group(2)),
                             "even_below": int(m.group(3))}
    missing = {"C1", "C2", "C3", "C4", "C5"} - set(out)
    if missing:
        raise ValueError(f"{path}: no counts for {sorted(missing)}")
    return out
