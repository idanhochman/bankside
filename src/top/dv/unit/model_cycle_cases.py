"""Cycle-by-cycle worked cases of the spec, read from its text at run time,
for the cycle-level model's tests (#115). Owner: DV.

- `theory_trace(letter)`: the theory of operation's pipeline tables (cases
  A, B, D, E, F, J, K): the program, the values before it, and per cycle
  the inputs and the events each stage cell states.
- `sweep_table()`: the [TOP-HAZ-3] distance sweep ("ok" / "old value").
- `busy_case(letter)`: interfaces.md's [TOP-IF-7] tables (cases P, Q, S).

Each reader fails loudly if the text it expects is gone or reads as
nothing. Values are lane 0 values in FP16, as the tables give them.
"""
import re
from dataclasses import dataclass, field

import numpy as np

from spec_md import section
from spec_cases import DOC, THEORY, code_blocks, strip_pcs

IFACE = DOC / "interfaces.md"

_ENTRY = r"((?:GRF_A|GRF_B|SRF_M|SRF_A)\[\d\])"
_NUM = r"(-?\d+(?:\.\d+)?)"


def fp16(v):
    """A decimal from the spec -> its FP16 bits."""
    return int(np.array([float(v)], dtype=np.float16).view(np.uint16)[0])


def _plain(cell):
    return cell.replace("**", "").replace("`", "").strip()


def _table(text):
    """The first Markdown table in `text`: (header cells, rows of cells)."""
    lines = [l for l in text.splitlines()]
    start = next(i for i, l in enumerate(lines) if l.lstrip().startswith("|"))
    rows = []
    for l in lines[start:]:
        if not l.lstrip().startswith("|"):
            break
        rows.append([c.strip() for c in l.strip().strip("|").split("|")])
    head, body = rows[0], [r for r in rows[2:]]
    for r in body:
        if len(r) != len(head):
            raise ValueError(f"table row with {len(r)} cells under a {len(head)}-cell header: {r}")
    return head, body


def _cycles(cell):
    """'5' -> [5]; '3, 4' -> [3, 4]."""
    return [int(c) for c in re.findall(r"\d+", cell)]


# ------------------------------------------------------------------ theory of operation


@dataclass
class Cycle:
    cycle: int                       # the table's cycle number
    rst_n: int
    trig: int
    s1_pc: int | None                # the slot's PC (a NOP slot: the NOP's)
    s1_bank: bool                    # the S1 cell names a bank read
    reads: list = field(default_factory=list)    # (pc, entry, bits) read in S2
    bank_data: list = field(default_factory=list)  # (pc, bits) bank_rd_data in S2
    acc: list = field(default_factory=list)      # (pc, entry, bits) MAC accumulator in S4
    write: tuple | None = None       # (pc, entry or "col N", bits) in S5
    after: int | None = None         # the "after the edge" column, bits


@dataclass
class Trace:
    letter: str
    program: dict                    # pc -> instruction text
    init: dict                       # "GRF_A[1]" -> bits; ("bank", col) -> bits
    after_of: str | None             # what the "after the edge" column shows
    cycles: list


def _program(block):
    """A listing of `PC n  text ; comment` lines; `--` lines are skipped
    (case J's reset)."""
    prog = {}
    for line in block.splitlines():
        line = line.split(";")[0].strip()
        if not line or line.startswith("--"):
            continue
        m = re.fullmatch(r"PC (\d+)\s+(.+)", line)
        if not m:
            raise ValueError(f"listing line {line!r} isn't 'PC n ...'")
        prog[int(m.group(1))] = m.group(2).strip()
    return prog


def _init(text):
    text = " ".join(text.split())
    init = {e: fp16(v) for e, v in re.findall(_ENTRY + r" = " + _NUM, text)}
    for col, v in re.findall(r"(?:EVEN|ODD)_BANK column (\d+) holds " + _NUM, text):
        init[("bank", int(col))] = fp16(v)
    return init


def _events(c, head, row):
    col = {h: i for i, h in enumerate(head)}

    def cell(name):
        return _plain(row[col[name]]) if name in col else "–"

    s1 = cell("S1")
    if s1 != "–":
        m = re.match(r"PC (\d+)", s1)
        c.s1_pc = int(m.group(1))
        c.s1_bank = "bank" in s1
        c.trig = 1
    s2 = cell("S2")
    if s2 != "–":
        pc = int(re.match(r"PC (\d+)", s2).group(1))
        body = s2.split("; removed")[0]
        for e, v in re.findall(r"(?:reads |, )" + _ENTRY + r" = " + _NUM, body):
            c.reads.append((pc, e, fp16(v)))
        for v in re.findall(r"bank_rd_data = " + _NUM, body):
            c.bank_data.append((pc, fp16(v)))
        if not c.reads and not c.bank_data:
            raise ValueError(f"S2 cell read as nothing: {s2!r}")
    s4 = cell("S4")
    m = re.search(r"PC (\d+): accumulator " + _ENTRY + r" = " + _NUM, s4)
    if m:
        c.acc.append((int(m.group(1)), m.group(2), fp16(m.group(3))))
    s5 = cell("S5")
    if s5 != "–":
        m = re.match(r"PC (\d+): .*?(" + _ENTRY[1:-1] + r"|col \d+) ← " + _NUM, s5)
        if not m:
            raise ValueError(f"S5 cell read as nothing: {s5!r}")
        c.write = (int(m.group(1)), m.group(2), fp16(m.group(3)))


def theory_trace(letter):
    """The pipeline table of case `letter` of the theory of operation."""
    text = THEORY.read_text(encoding="utf-8")
    m = re.search(rf"[Cc]ase {letter}[:,]", text)
    if not m:
        raise ValueError(f"theory of operation: no case {letter}")
    rest = text[m.start():]
    t_at = rest.index("| Cycle |")
    l_at = rest.find("```")
    if letter == "K":                             # "the same two slots": case J's program and values
        j = theory_trace("J")
        program, init = j.program, j.init
    else:
        if l_at < 0 or l_at > t_at:
            raise ValueError(f"case {letter}: no listing before its table")
        program = _program(code_blocks(rest[l_at:])[0])
        init = _init(rest[:l_at])
    head, body = _table(rest[t_at:])
    after_of = None
    for h in head:
        mm = re.match(r"(.*) after the edge", h)
        if mm:
            after_of = mm.group(1).strip()
    cycles = []
    for row in body:
        rst = row[head.index("`rst_n`")] if "`rst_n`" in head else "1"
        for n in _cycles(row[0]):
            c = Cycle(n, int(rst), 0, None, False)
            _events(c, head, row)
            if "`trig_valid`" in head and int(row[head.index("`trig_valid`")]) != c.trig:
                raise ValueError(f"case {letter} cycle {n}: trig_valid and S1 disagree")
            if after_of is not None:
                c.after = fp16(_plain(row[-1]))
            cycles.append(c)
    if [c.cycle for c in cycles] != list(range(1, len(cycles) + 1)):
        raise ValueError(f"case {letter}: cycles not 1, 2, 3...: {[c.cycle for c in cycles]}")
    if not any(c.write for c in cycles) or not program or not init:
        raise ValueError(f"case {letter}: read as nothing")
    return Trace(letter, program, init, after_of, cycles)


def sweep_table():
    """{k: (S2 source, MAC accumulator)} from the distance sweep, the
    write-through (chosen) columns: "ok" or "old value"."""
    text = section(THEORY, "### Worked case: the distance, cycle by cycle")
    head, body = _table(text[text.index("| k |"):])
    s2 = head.index("S2 source, write-through (chosen)")
    acc = head.index("MAC accumulator, write-through (chosen)")
    out = {int(r[0]): (r[s2], r[acc]) for r in body}
    if sorted(out) != [1, 2, 3, 4]:
        raise ValueError(f"sweep table: k = 1 to 4 expected, found {sorted(out)}")
    return out


# ------------------------------------------------------------------ interfaces.md


@dataclass
class BusyRow:
    cycle: int
    trig: int
    issued: str                      # "PC 0 MOV ...", "PC 1 NOP slot", "–"
    in_flight: tuple                 # (("S2", pc), ...)
    nop_left: int
    loop_active: int
    busy: int
    cfg: str                         # "takes effect" or "ignored"


def busy_case(letter):
    """(program text, [BusyRow]) of case P, Q or S of [TOP-IF-7]."""
    text = IFACE.read_text(encoding="utf-8")
    m = re.search(rf"\*Case {letter}:", text)
    if not m:
        raise ValueError(f"interfaces.md: no case {letter}")
    rest = text[m.start():]
    prog = strip_pcs(code_blocks(rest)[0])
    head, body = _table(rest[rest.index("| Cycle |"):])
    ix = {h: i for i, h in enumerate(head)}
    rows = []
    for r in body:
        fl = tuple((s, int(p)) for s, p in re.findall(r"(S\d): PC (\d+)", r[ix["In S2 to S5"]]))
        rows.append(BusyRow(int(r[0]), int(r[ix["`trig_valid`"]]), _plain(r[ix["Slot issued (S1)"]]),
                            fl, int(r[ix["NOP slots left"]]), int(r[ix["`loop_active`"]]),
                            int(_plain(r[ix["`busy`"]])), r[ix["configuration write"]]))
    if len(rows) < 5:
        raise ValueError(f"case {letter}: too few rows")
    return prog, rows
