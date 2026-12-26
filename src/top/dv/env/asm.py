"""The bankside assembler, disassembler and programming-rule checks. Owner: DV.

Written to src/top/dv/unit_testplan.md ("The ISA tables and the assembler"),
from the programmer's guide's syntax and the ISA yaml (through isa.py).

    prog = assemble(text)                    # raises AsmError on any finding
    prog = assemble(text, allow={"HAZ-3"})   # waive named checks one by one
    prog.words, prog.findings                # waived findings are still listed
    text, notes = disasm(word, pc)
    word = encode("MAC", dst="GRF_B", dst_idx=0, src0="EVEN_BANK", src1="SRF_M", src2=7)

Syntax ([programmer's guide, Assembler syntax], plus the plan's decision 8):
one instruction per line, operands DST, SRC0, SRC1 (, SRC2) comma separated,
`;` starts a comment, a bank operand has no index, `MOV(RELU)` is one token;
exact upper-case names; numbers decimal or 0x; JUMP's offset written with its
`-` (`JUMP -3, 7`); no labels; `.word 0x...` places a raw word.

Every finding has a `check` (the name a waiver uses, or the kind of error
that can't be waived) and a `rule` (the spec's ID where there is one).

Waivable checks:
    illegal  an illegal word of [TOP-ISA-2] other than a JUMP's range
    ISA-14   a JUMP whose IMM0 isn't 1 to its PC ([TOP-ISA-14], [TOP-ISA-26])
    ISA-6    a JUMP inside another loop's body
    ISA-7    a JUMP at a JUMP's target, or right after a JUMP
             (ISA-6 and ISA-7 as the guide's "JUMP rules: the text and the
             run" defines them, #145: only a JUMP that keeps ISA-14 and has
             IMM1 >= 1 has a target and a body)
    HAZ-3    a source read fewer than 3 slots after its producer
Not waivable: syntax, name, index, imm, relu, mad-index, length. Use `.word`
or encode() to build what the syntax can't say.
"""
from dataclasses import dataclass, field
import re

import isa

WAIVABLE = ("illegal", "HAZ-3", "ISA-6", "ISA-7", "ISA-14")
CRF_ENTRIES = 32          # theory_of_operation.md, register files: CRF 32 x 32-bit

_RULE = {"ISA-6": "TOP-ISA-6", "ISA-7": "TOP-ISA-7", "ISA-14": "TOP-ISA-14",
         "HAZ-3": "TOP-HAZ-3"}


@dataclass
class Finding:
    check: str            # waiver name, or syntax/name/index/imm/relu/mad-index/length
    rule: str             # spec ID ("TOP-ISA-15", ...) or a short label
    line: int | None      # 1-based source line
    pc: int | None
    message: str

    def __str__(self):
        where = f"line {self.line}" if self.line is not None else f"PC {self.pc}"
        return f"{where}: {self.rule}: {self.message}"


class AsmError(Exception):
    def __init__(self, findings):
        self.findings = findings
        super().__init__("\n".join(str(f) for f in findings))


@dataclass
class Program:
    words: list
    lines: list                       # source line of each PC
    findings: list = field(default_factory=list)   # all, waived ones included
    notes: dict = field(default_factory=dict)      # pc -> [str]

    @property
    def checks(self):
        return {f.check for f in self.findings}


_NUM = r"(?:0x[0-9A-Fa-f]+|\d+)"
_MNEM = re.compile(r"^([A-Za-z_]+)(\([A-Za-z]+\))?(?:\s+(.*))?$")
_OPND = re.compile(r"^([A-Za-z_0-9]+)(?:\[([^\]]*)\])?$")


def _num(s):
    return int(s, 0) if re.fullmatch(_NUM, s) else None


class _LineError(Exception):
    def __init__(self, check, rule, message):
        self.check, self.rule, self.message = check, rule, message


def _operand(text):
    m = _OPND.fullmatch(text)
    if not m:
        raise _LineError("syntax", "syntax", f"can't parse operand {text!r}")
    name, idx = m.group(1), m.group(2)
    if name not in isa.OPERANDS:
        raise _LineError("name", "name", f"unknown operand {name!r}")
    if isa.is_bank(name):
        if idx is not None:
            raise _LineError("index", "TOP-ISA-9", f"a bank operand has no index: {text!r}")
        return name, None
    if idx is None:
        raise _LineError("index", "index", f"{name} needs an index")
    n = _num(idx.strip())
    if n is None or not 0 <= n < isa.OPERAND_ENTRIES[name]:
        raise _LineError("index", "index",
                         f"index {idx!r} of {name} outside 0 to {isa.OPERAND_ENTRIES[name] - 1}")
    return name, n


def _imm(text, lo, hi, what):
    n = _num(text)
    if n is None:
        raise _LineError("syntax", "syntax", f"{what}: {text!r} is not a number")
    if not lo <= n <= hi:
        raise _LineError("imm", "imm", f"{what} {n} outside {lo} to {hi}")
    return n


def _field_max(fmt, name):
    msb, lsb = isa.FORMATS[fmt][name]
    return (1 << (msb - lsb + 1)) - 1


def _parse_line(code):
    """One instruction line, comment stripped, not empty -> word."""
    if code.startswith("."):
        m = re.fullmatch(r"\.word\s+(\S+)", code)
        if not m:
            raise _LineError("syntax", "syntax", f"unknown directive {code!r}")
        return _imm(m.group(1), 0, isa.WORD_MASK, ".word")
    m = _MNEM.fullmatch(code)
    if not m:
        raise _LineError("syntax", "syntax", f"can't parse {code!r}")
    mnem, suffix, rest = m.group(1), m.group(2), m.group(3)
    if mnem not in isa.INSTRS:
        raise _LineError("name", "name", f"unknown mnemonic {mnem!r}")
    ins = isa.INSTRS[mnem]
    relu = 0
    if suffix is not None:
        if suffix != "(RELU)":
            raise _LineError("syntax", "syntax", f"unknown modifier {suffix!r}")
        if ins.relu != "allowed":
            # FILL ignores R ([TOP-ISA-16]): asking for it is a mistake (plan, decision 8).
            rule = "TOP-ISA-16" if ins.relu == "ignored" else "TOP-ISA-30"
            raise _LineError("relu", rule, f"(RELU) is for MOV only, not {mnem}")
        relu = 1
    ops = [o.strip() for o in rest.split(",")] if rest is not None and rest.strip() else []
    if any(o == "" for o in ops):
        raise _LineError("syntax", "syntax", "empty operand")

    if ins.format == "control":
        want = {"NOP": 1, "JUMP": 2, "EXIT": 0}[mnem]
        if len(ops) != want:
            raise _LineError("syntax", "syntax", f"{mnem} takes {want} operand(s), got {len(ops)}")
        w = isa.put(0, "control", "opcode", ins.opcode)
        if mnem == "NOP":
            w = isa.put(w, "control", "imm0", _imm(ops[0], 0, _field_max("control", "imm0"), "NOP IMM0"))
        elif mnem == "JUMP":
            if not re.fullmatch(r"-" + _NUM, ops[0]):
                raise _LineError("syntax", "syntax",
                                 f"JUMP's offset is written with its '-': {ops[0]!r}")
            w = isa.put(w, "control", "imm0",
                        _imm(ops[0][1:], 0, _field_max("control", "imm0"), "JUMP IMM0"))
            w = isa.put(w, "control", "imm1",
                        _imm(ops[1], 0, _field_max("control", "imm1"), "JUMP IMM1"))
        return w

    fields = ins.operand_fields
    if len(ops) != len(fields):
        raise _LineError("syntax", "syntax",
                         f"{mnem} takes {len(fields)} operands ({', '.join(f.upper() for f in fields)}), got {len(ops)}")
    parsed = dict(zip(fields, (_operand(o) for o in ops)))
    fmt = ins.format
    w = isa.put(0, fmt, "opcode", ins.opcode)
    for f, (name, _) in parsed.items():
        w = isa.put(w, fmt, f, isa.OPERANDS[name])
    for f in ("dst", "src0"):
        idx = parsed[f][1]
        w = isa.put(w, fmt, f + "_idx", 0 if idx is None else idx)   # [TOP-ISA-9]
    if fmt == "data":
        return isa.put(w, fmt, "relu", relu)
    # ALU: src1_idx, src2.
    s1_idx = parsed["src1"][1]
    if "src2" in parsed:                     # MAD: src2's index is SRC1# ([TOP-ISA-20])
        s2_idx = parsed["src2"][1]
        if s1_idx is not None and s2_idx is not None and s1_idx != s2_idx:
            raise _LineError("mad-index", "TOP-ISA-20",
                             f"MAD's SRF_A index must equal src1's: {parsed['src1'][0]}[{s1_idx}] "
                             f"and {parsed['src2'][0]}[{s2_idx}]")
        idx = s1_idx if s1_idx is not None else (s2_idx if s2_idx is not None else 0)
        w = isa.put(w, fmt, "src1_idx", idx)
    else:
        w = isa.put(w, fmt, "src1_idx", 0 if s1_idx is None else s1_idx)
        # [TOP-ISA-1]: 0 into ignored SRC2, except MAC's: GRF_B.
        w = isa.put(w, fmt, "src2", isa.ignored_fields(isa.decode(w)).get("src2", 0))
    return w


def assemble(text, allow=()):
    """Assemble `text`. Returns a Program; raises AsmError listing every
    finding not waived by `allow`."""
    allow = set(allow)
    bad = allow - set(WAIVABLE)
    if bad:
        raise ValueError(f"unknown waivers {sorted(bad)}; known: {WAIVABLE}")
    findings, words, lines, notes = [], [], [], {}
    for n, raw in enumerate(text.splitlines(), start=1):
        code = raw.split(";", 1)[0].strip()
        if not code:
            continue
        pc = len(words)
        if pc == CRF_ENTRIES:
            findings.append(Finding("length", "CRF", n, pc,
                                    f"more than the CRF's {CRF_ENTRIES} entries"))
        try:
            w = _parse_line(code)
        except _LineError as e:
            findings.append(Finding(e.check, e.rule, n, pc, e.message))
            w = None
        words.append(w)
        lines.append(n)
    if not any(f.check in ("syntax", "name", "index", "imm", "relu", "mad-index", "length")
               for f in findings):
        for pc, w in enumerate(words):
            legal, rule, reason = isa.legality(w, pc)
            if not legal:
                check = "ISA-14" if rule == "TOP-ISA-26" else "illegal"
                findings.append(Finding(check, "TOP-ISA-14" if check == "ISA-14" else rule,
                                        lines[pc], pc, reason))
            note = isa.nonzero_ignored(w)
            if note:
                notes[pc] = note
        findings += check_rules(words, lines)
    prog = Program(words, lines, findings, notes)
    blocking = [f for f in findings if f.check not in allow]
    if blocking:
        raise AsmError(blocking)
    return prog


# ---------------------------------------------------------------- rules


def _jump_ok(d, pc):
    return d.name == "JUMP" and 1 <= d.fields["imm0"] <= pc


def reads_writes(word):
    """The register-file entries a legal word reads in S2 and writes in S5,
    as sets of (file, index). The MAC accumulator is not a read here
    ([TOP-HAZ-4]); banks are not entries."""
    d = isa.decode(word)
    if d.name is None or not isa.legality(word)[0] or d.format == "control":
        return set(), set()
    f = d.fields

    def entry(fld):
        name = d.ops[fld]
        return None if isa.is_bank(name) else (name, f[fld + "_idx"])

    reads = {entry(x) for x in ("src0", "src1") if x in d.ops} - {None}
    if d.name == "MAD":                      # the addend SRF_A[SRC1#] ([TOP-ISA-20])
        reads.add(("SRF_A", f["src1_idx"]))
    writes = {entry("dst")} - {None}
    return reads, writes


def check_rules(words, lines=None, trace=None):
    """The programming rules visible in the program text: [TOP-ISA-6],
    [TOP-ISA-7] (by the text of the program) and [TOP-HAZ-3] (along the one
    run from PC 0, in slots). Illegal words are taken as the hardware runs
    them (a one-slot NOP). Returns a list of Findings. With `trace` a list,
    appends (slot, pc or None for a held-over NOP 1 slot, reads, writes) for
    each slot issued, for review pages."""
    n = len(words)
    lines = lines or [None] * n
    out = []
    seen = set()

    def add(check, pc, msg, key=None):
        k = (check, pc, key)
        if k in seen:
            return
        seen.add(k)
        out.append(Finding(check, _RULE[check], lines[pc], pc, msg))

    dec = [isa.decode(w) for w in words]

    def next_pc(p):
        if p + 1 < n:
            return p + 1
        return 0 if n == CRF_ENTRIES else None

    # [TOP-ISA-7] and [TOP-ISA-6], the program-text rules of the guide's
    # "JUMP rules: the text and the run" (#145):
    #  - only a JUMP that keeps [TOP-ISA-14] counts; an illegal JUMP has no
    #    body, no target and no "after" (it is reported under [TOP-ISA-14] only);
    #  - only one that also has IMM1 >= 1 has a target and a body;
    #  - a JUMP word (legal or not) at a target or right after counts for [TOP-ISA-7];
    #  - only a JUMP that keeps [TOP-ISA-14] counts as lying in a body.
    for p, d in enumerate(dec):
        if d.name != "JUMP" or not _jump_ok(d, p):
            continue
        t = p - d.fields["imm0"]
        has_loop = d.fields["imm1"] >= 1        # IMM1 = 0: no target, no body ([TOP-ISA-13])
        if has_loop and dec[t].name == "JUMP":
            add("ISA-7", p, f"the JUMP's target, PC {t}, is a JUMP", key="target")
        q = next_pc(p)
        if q is not None and dec[q].name == "JUMP":
            add("ISA-7", q, f"a JUMP right after the JUMP at PC {p}", key="after")
        if has_loop:
            for q in range(t, p):
                if _jump_ok(dec[q], q):
                    add("ISA-6", q, f"a JUMP inside the body of the loop at PC {p} (PC {t} to {p - 1})",
                        key=p)

    # [TOP-HAZ-3]: run the control flow slot by slot ([TOP-ISA-3], [TOP-ISA-4],
    # [TOP-ISA-12], [TOP-ISA-26], [TOP-ISA-27], [TOP-ISA-28], [TOP-ISA-8]).
    rw = [reads_writes(w) for w in words]
    nslots = [isa.slots(w) for w in words]
    pc, active, cnt, held = 0, False, 0, False
    slot = 0
    last = {}                                   # entry -> (slot, pc) of its newest producer
    visited = set()
    for _ in range(1_000_000):
        if pc is None or pc >= n:
            break                               # ran off the end of a short program
        window = frozenset((e, slot - s) for e, (s, _) in last.items() if slot - s < 3)
        state = (pc, active, cnt, held, window)
        if state in visited:
            break                               # the run repeats from here on
        visited.add(state)
        # S1: resolve JUMPs, at most one per slot.
        first = True
        issued = None
        while True:
            d = dec[pc]
            if d.name != "JUMP":
                issued = pc
                break
            if not first:                       # [TOP-ISA-27]: held over, the slot is NOP 1
                held = True
                break
            if not _jump_ok(d, pc):             # [TOP-ISA-26]: one-slot NOP
                issued = pc
                break
            first = False
            held = False
            imm0, imm1 = d.fields["imm0"], d.fields["imm1"]
            if not active:
                if imm1 >= 1:
                    active, cnt, pc = True, imm1 - 1, pc - imm0
                else:
                    pc = next_pc(pc)
            elif cnt != 0:
                cnt, pc = cnt - 1, pc - imm0
            else:
                active, pc = False, next_pc(pc)
            if pc is None:
                break
        if pc is None:
            break
        if issued is None:                      # the held-over NOP 1 slot
            if trace is not None:
                trace.append((slot, None, set(), set()))
            slot += 1
            continue
        held = False
        d = dec[issued]
        if d.name == "EXIT":
            if trace is not None:
                trace.append((slot, issued, set(), set()))
            break                               # one run ends here (plan, decision 9)
        reads, writes = rw[issued]
        for e in sorted(reads):
            if e in last and slot - last[e][0] < 3:
                ps, pp = last[e]
                add("HAZ-3", issued,
                    f"reads {e[0]}[{e[1]}] {slot - ps} slot(s) after PC {pp} writes it "
                    f"(needs 3: 2 slots between)", key=(e, pp))
        if trace is not None:
            trace.append((slot, issued, reads, writes))
        for e in writes:
            last[e] = (slot, issued)
        slot += 1 if (d.name == "JUMP") else nslots[issued]
        pc = next_pc(issued)
    return out


# ---------------------------------------------------------------- disassembler


def _opnd_text(name, idx):
    return name if isa.is_bank(name) else f"{name}[{idx}]"


def disasm(word, pc=None):
    """`word` as a line in the assembler's form, and notes: each reason it is
    illegal (with `pc`, for a JUMP's range) and each ignored field or unused
    bit that isn't what the assembler writes."""
    d = isa.decode(word)
    notes = []
    legal, rule, reason = isa.legality(word, pc)
    if not legal:
        notes.append(f"illegal ({rule}): {reason}")
    if d.name is None or any(v is None for v in d.ops.values()):
        return f".word 0x{word:08X}", notes
    notes += isa.nonzero_ignored(word)
    f = d.fields
    if d.name == "NOP":
        return f"NOP {f['imm0']}", notes
    if d.name == "JUMP":
        return f"JUMP -{f['imm0']}, {f['imm1']}", notes
    if d.name == "EXIT":
        return "EXIT", notes
    ins = isa.INSTRS[d.name]
    mnem = d.name + ("(RELU)" if (ins.relu == "allowed" and f["relu"]) else "")
    parts = [_opnd_text(d.ops["dst"], f["dst_idx"]), _opnd_text(d.ops["src0"], f["src0_idx"])]
    if "src1" in d.ops:
        parts.append(_opnd_text(d.ops["src1"], f["src1_idx"]))
    if "src2" in d.ops:
        parts.append(_opnd_text(d.ops["src2"], f["src1_idx"]))
    if d.format == "alu" and f["aam"]:
        notes.append("A = 1 can't be written in the assembler's syntax")
    return f"{mnem} " + ", ".join(parts), notes


def encode(mnemonic, fields=None, unused=0, **kw):
    """A word from named field values, ignored fields included ([TOP-ISA-1],
    [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-25]). Operand fields take an operand
    name or a code (6 and 7 included); a field not given is 0; `unused`
    sets bits no field covers. No legality check: see isa.legality()."""
    vals = dict(fields or {}, **kw)
    ins = isa.INSTRS[mnemonic]
    fmt = ins.format
    w = isa.put(0, fmt, "opcode", ins.opcode)
    for name, v in vals.items():
        if name not in isa.FORMATS[fmt] or name == "opcode":
            raise ValueError(f"{mnemonic} ({fmt} format) has no field {name!r}")
        if isinstance(v, str):
            v = isa.OPERANDS[v]
        w = isa.put(w, fmt, name, v)
    if unused & ~isa.unused_mask(fmt):
        raise ValueError(f"unused=0x{unused:08X} sets bits of fields")
    return w | unused
