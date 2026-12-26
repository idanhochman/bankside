"""Worked cases read out of the spec text at run time. Owner: DV.

The unit tests take the guide's syntax block, instruction words, programs
and tables from the merged spec, never from a copy, so they check what the
spec states today. Each reader fails loudly if the text it expects is gone.
"""
import re
from pathlib import Path

from spec_md import section

DOC = Path(__file__).resolve().parents[2] / "doc"
GUIDE = DOC / "programmers_guide.md"
THEORY = DOC / "theory_of_operation.md"

_WORD = r"0x[0-9A-Fa-f]{8}"
_INSTR = r"(?:NOP|JUMP|EXIT|MOV|FILL|ADD|MUL|MAD|MAC)(?:\(RELU\))?(?: [^`]*)?"


def code_blocks(text):
    return re.findall(r"```[a-z]*\n(.*?)```", text, flags=re.S)


def strip_pcs(block):
    """A listing with `PC n  ` prefixes -> program text; checks PC 0, 1, 2..."""
    out = []
    for i, line in enumerate(l.strip() for l in block.splitlines() if l.strip()):
        m = re.match(r"PC (\d+)\s+(.*)$", line)
        if not m or int(m.group(1)) != i:
            raise ValueError(f"listing line {i} isn't 'PC {i} ...': {line!r}")
        out.append(m.group(2))
    return "\n".join(out) + "\n"


def syntax_lines():
    """The lines of the guide's assembler-syntax block."""
    blocks = code_blocks(section(GUIDE, "## Assembler syntax"))
    return [l for l in blocks[0].splitlines() if l.strip()]


def word_pairs():
    """(instruction, word, illegal, where) for every instruction-and-word
    pair in the guide: table rows with an instruction cell and a bankside
    word column ("Word" or "bankside word"), and inline pairs written
    `INSTR` (`0x...`) or `INSTR` assembles to `0x...`."""
    text = GUIDE.read_text(encoding="utf-8")
    pairs = []
    header = None
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if set(line) <= set("|-: "):
            continue
        cols = [i for i, h in enumerate(header) if h.lower() in ("word", "bankside word")]
        if not cols or not re.fullmatch(rf"`{_INSTR}`", cells[0]):
            continue
        word = cells[cols[0]].strip("`")
        if not re.fullmatch(_WORD, word):
            continue
        illegal = any("illegal" in c for c in cells[cols[0] + 1:])
        pairs.append((cells[0].strip("`"), int(word, 16), illegal, f"guide line {n}"))
    for m in re.finditer(rf"`({_INSTR})` (?:\(|assembles to )`({_WORD})`", text):
        n = text.count("\n", 0, m.start()) + 1
        pairs.append((m.group(1), int(m.group(2), 16), False, f"guide line {n}"))
    return pairs


def gemv():
    blocks = code_blocks(section(GUIDE, "### GEMV partial sum (no loop)"))
    return blocks[0]


def relu_loop(n):
    """The guide's in-place ReLU loop with n filled in (n - 1 computed)."""
    block = code_blocks(section(GUIDE, "### ReLU in place over n columns (loop)"))[0]
    if "n-1" not in block:
        raise ValueError("ReLU example: no 'n-1' to fill in")
    return block.replace("n-1", str(n - 1))


def jump_cases():
    """{case number: program text} of the guide's 'When a JUMP rule is
    broken' worked cases (6 to 9), PC prefixes stripped."""
    text = section(GUIDE, "#### When a JUMP rule is broken")
    out = {}
    for m in re.finditer(r"\*Case (\d+):[^\n]*\n.*?```\n(.*?)```", text, flags=re.S):
        out[int(m.group(1))] = strip_pcs(m.group(2))
    return out


def jump_rules_case():
    """The worked program of the guide's 'JUMP rules: the text and the run'
    (where the options of #145 differ), PC prefixes stripped."""
    text = section(GUIDE, "### JUMP rules: the text and the run")
    m = re.search(r"\*\*Worked case: where the options differ\.\*\*.*?```\n(.*?)```", text, flags=re.S)
    if not m:
        raise ValueError("guide, JUMP rules: no 'Worked case: where the options differ' listing")
    return strip_pcs(m.group(1))


def jump_rules_model():
    """The program-text rules of src/top/doc/examples/jump_rules.py (the
    architect's model of #145), taken out of the script without running it:
    {'WORDS': [...], 'text': text(prog) -> (isa6 pairs, isa7 pairs), ...}.
    Only the definitions named below are executed; the script's own checks
    at module level are not."""
    import ast
    path = DOC / "examples" / "jump_rules.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    want_defs = {"is_jump", "keeps14", "text"}
    want_vars = {"MOV", "EXIT", "WORDS"}
    keep = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            keep.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in want_defs:
            keep.append(node)
        elif isinstance(node, ast.Assign):
            names = {n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)}
            if names and names <= want_vars:
                keep.append(node)
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(path), "exec"), ns)
    missing = (want_defs | want_vars) - set(ns)
    if missing:
        raise ValueError(f"{path}: no {sorted(missing)}")
    return ns


def isa2_case():
    """The worked program of [TOP-ISA-2] (PC 1 illegal)."""
    text = section(GUIDE, "## Illegal instructions")
    return strip_pcs(code_blocks(text)[0])


def theory_case(letter):
    """The program of a lettered case of the theory of operation whose
    listing is the first code block after 'Case <letter>'."""
    text = THEORY.read_text(encoding="utf-8")
    m = re.search(rf"Case {letter}[:,].*?```\n(.*?)```", text, flags=re.S)
    if not m:
        raise ValueError(f"theory of operation: no Case {letter} listing")
    return strip_pcs(m.group(1))


def opcode_table():
    """{opcode: name} and {code: operand} of the guide's codes table, and
    the reserved opcode and operand cells as written."""
    text = section(GUIDE, "## Opcodes and operand codes")
    ops, codes, reserved_ops, reserved_codes = {}, {}, None, None
    for line in text.splitlines():
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if c[0] == "Opcode":
            continue
        if re.fullmatch(r"\d+", c[0]):
            ops[int(c[0])] = c[1]
        elif c[1] == "reserved":
            reserved_ops = c[0]
        if re.fullmatch(r"\d+", c[4]):
            codes[int(c[4])] = c[5]
        elif c[5] == "reserved":
            reserved_codes = c[4]
    return ops, codes, reserved_ops, reserved_codes


def stated_counts():
    """{op: bankside count} of the guide's 'Legal combinations compared
    with the paper' table (MOV's is pairs)."""
    text = section(GUIDE, "### Legal combinations compared with the paper")
    out = {}
    for line in text.splitlines():
        m = re.match(r"\| (MUL|ADD|MAC|MAD|MOV|FILL) \| (\d+)", line)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def anemos_layout():
    """{field: (msb, lsb)} of the ANEMOS bits column of the guide's
    "ANEMOS's layout" table (R and A both bit 15)."""
    text = section(GUIDE, "### ANEMOS's layout")
    out = {}
    for line in text.splitlines():
        m = re.match(r"\| (OPCODE|IMM0|IMM1|DST#?|SRC0#?|SRC1#?|SRC2|A \(AAM\)|R \(RELU\)) \| [^|]+ \| "
                     r"(\d+)(?:–(\d+))? \|", line)
        if m:
            msb = int(m.group(2))
            out[m.group(1).split(" ")[0]] = (msb, int(m.group(3)) if m.group(3) else msb)
    if len(out) != 12:
        raise ValueError(f"guide, ANEMOS's layout: read {len(out)} of 12 fields: {sorted(out)}")
    return out


def anemos_translations():
    """(instruction, ANEMOS word, bankside word) of the guide's worked
    translation table, under "ANEMOS's layout"."""
    text = section(GUIDE, "### ANEMOS's layout")
    out = []
    for line in text.splitlines():
        m = re.match(rf"\| `({_INSTR})` \| ({_WORD}) \| ({_WORD}) \|", line)
        if m:
            out.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16)))
    if len(out) < 3:
        raise ValueError(f"guide, worked translation: {len(out)} rows")
    return out


def jump_loop_case():
    """The guide's `JUMP -1, 2` worked case (the loop state, "### JUMP"),
    PC prefixes stripped."""
    text = section(GUIDE, "### JUMP")
    m = re.search(r"\*\*Worked case\.\*\* The loop state through `JUMP -1, 2`.*?```\n(.*?)```", text, flags=re.S)
    if not m:
        raise ValueError("guide, JUMP: no 'Worked case. The loop state through `JUMP -1, 2`' listing")
    return strip_pcs(m.group(1))
