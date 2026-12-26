"""Worked control-flow cases of the programmer's guide, read from its text
at run time, for the model's tests. Owner: DV.

Kept apart from spec_cases.py (the assembler's readers) so the two can
change independently. Each reader fails loudly if the text it expects is
gone. The programs themselves come from spec_cases.jump_cases().
"""
import re

from spec_md import section, table_rows
from spec_cases import GUIDE, code_blocks, strip_pcs


def _issued(cell):
    """An 'issued' cell -> (kind, pc): 'PC 0 MOV' -> ('OP', 0); 'PC 2 EXIT'
    -> ('EXIT', 2); 'PC 1 JUMP illegal' -> ('ILLJ', 1); 'NOP 1 (the JUMP
    at PC 2 waits)' -> ('HOLD', 2)."""
    m = re.fullmatch(r"PC (\d+) (MOV|EXIT|JUMP illegal)", cell)
    if m:
        return {"MOV": "OP", "EXIT": "EXIT", "JUMP illegal": "ILLJ"}[m.group(2)], int(m.group(1))
    m = re.fullmatch(r"NOP 1 \(the JUMP at PC (\d+) waits\)", cell)
    if m:
        return "HOLD", int(m.group(1))
    raise ValueError(f"guide: can't read the issued cell {cell!r}")


def _loop_after(cell):
    """'active 0' -> (0, None); 'active 1, cnt 0' -> (1, 0)."""
    m = re.fullmatch(r"active (\d)(?:, cnt (\d+))?", cell)
    if not m:
        raise ValueError(f"guide: can't read the loop-state cell {cell!r}")
    return int(m.group(1)), None if m.group(2) is None else int(m.group(2))


def jump_case_tables():
    """{case: [(slot, kind, pc, err_illegal, active, cnt)]} from the
    bankside columns of the guide's cases 6 to 9."""
    text = section(GUIDE, "#### When a JUMP rule is broken")
    out = {}
    for m in re.finditer(r"\*Case (\d+):.*?\n(\| Slot \| bankside: issued.*?)\n\n", text, flags=re.S):
        rows = []
        for c in table_rows(m.group(2), 6):
            kind, pc = _issued(c[1])
            act, cnt = _loop_after(c[3])
            rows.append((int(c[0]), kind, pc, int(c[2]), act, cnt))
        out[int(m.group(1))] = rows
    if sorted(out) != [6, 7, 8, 9]:
        raise ValueError(f"guide: cases 6 to 9 expected, found {sorted(out)}")
    return out


def loop_trace():
    """The guide's `JUMP -1, 2` worked case: (program text, rows), each row
    (slot, jump pc or None, active after, cnt after, taken, issued kind,
    issued pc, pc after), from the table under [TOP-ISA-14]."""
    text = section(GUIDE, "### JUMP")
    m = re.search(r"\*\*Worked case\.\*\* The loop state through `JUMP -1, 2`.*?```\n(.*?)```", text,
                  flags=re.S)
    if not m:
        raise ValueError("guide: the JUMP -1, 2 worked case is gone")
    prog = strip_pcs(m.group(1))
    rows = []
    for c in table_rows(text[m.end():m.end() + 2000], 4):
        jump = c[1]
        if jump == "–":
            jpc = act = cnt = taken = None
        else:
            j = re.fullmatch(r"PC (\d+): active (\d)(?: → (\d))?, cnt (–|\d+)(?: → (\d+))?, "
                             r"(jump to \d+|fall through)", jump)
            if not j:
                raise ValueError(f"guide: can't read the JUMP cell {jump!r}")
            jpc = int(j.group(1))
            act = int(j.group(3) if j.group(3) is not None else j.group(2))
            cnt_after = j.group(5) if j.group(5) is not None else j.group(4)
            cnt = None if cnt_after == "–" else int(cnt_after)
            taken = j.group(6).startswith("jump")
        kind, pc = _issued(c[2])
        rows.append((int(c[0]), jpc, act, cnt, taken, kind, pc, int(c[3])))
    if len(rows) < 3:
        raise ValueError("guide: the JUMP -1, 2 table has too few rows")
    return prog, rows


def isa2_table():
    """The bankside column of the [TOP-ISA-2] worked case: [(slot, text)]."""
    text = section(GUIDE, "## Illegal instructions")
    return [(int(c[0]), c[1]) for c in table_rows(text, 4)]
