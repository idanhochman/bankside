"""Read a table out of a spec's Markdown text. Owner: DV.

Shared by the fp16 units' `spec_tables.py`: the tests read the worked cases
and the check counts from the merged spec at run time, never from a copy,
so they always apply what the spec states.
"""
import re


def section(path, heading):
    """The text under the Markdown heading `heading` (e.g. "### Worked
    cases"), up to the next heading of the same or a higher level."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    level = len(heading) - len(heading.lstrip("#"))
    parts = text.split(heading + "\n", 1)
    if len(parts) != 2:
        raise ValueError(f"{path}: no heading {heading!r}")
    stop = re.search(r"^#{1,%d} " % level, parts[1], flags=re.M)
    return parts[1][:stop.start()] if stop else parts[1]


def table_rows(text, ncols, first=r"\d+"):
    """The rows of the Markdown tables in `text` that have `ncols` cells and
    whose first cell matches `first`, as lists of stripped cell strings."""
    rows = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == ncols and re.fullmatch(first, cells[0]):
            rows.append(cells)
    return rows
