"""The assembler against the programmer's guide and the yaml. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_asm.py: the assembler". Expected
words come from the guide's text (spec_cases.py) or are taken apart with the
yaml's bit ranges, read here, never through isa.py's tables.
"""
import itertools
import re

import pytest
import yaml

import asm
import isa
import spec_cases

with open(isa.YAML_PATH, encoding="utf-8") as _f:
    Y = yaml.safe_load(_f)
CODES = {n: b["code"] for n, b in Y["operands"].items()}
BANK = {n for n, b in Y["operands"].items() if b["kind"] == "bank"}


def fld(word, fmt, name):
    msb, lsb = Y["formats"][fmt]["fields"][name]
    return (word >> lsb) & ((1 << (msb - lsb + 1)) - 1)


def unused(fmt):
    m = 0
    for msb, lsb in Y["formats"][fmt]["fields"].values():
        m |= ((1 << (msb - lsb + 1)) - 1) << lsb
    return 0xFFFFFFFF & ~m


def norm(line):
    """A guide line in a canonical spacing, comment dropped."""
    line = line.split(";")[0].strip()
    return re.sub(r"\s*,\s*", ", ", re.sub(r"\s+", " ", line))


def at_legal_pc(line):
    """Program text placing `line` at a PC where a JUMP's IMM0 is in range."""
    m = re.match(r"JUMP -(\d+)", line)
    return "NOP 1\n" * (int(m.group(1)) if m else 0) + line + "\n"


def test_asm_guide_syntax():
    """[TOP-ISA-1]: every line of the guide's syntax block assembles and
    disassembles back to itself."""
    lines = spec_cases.syntax_lines()
    assert len(lines) >= 10
    for line in lines:
        prog = asm.assemble(at_legal_pc(line))
        pc = len(prog.words) - 1
        text, notes = asm.disasm(prog.words[-1], pc)
        assert norm(text) == norm(line) and notes == [], line


def test_asm_guide_words():
    """[TOP-ISA-1], [TOP-ISA-2], [TOP-ISA-23]: every instruction-and-word
    pair of the guide; illegal ones only with allow=illegal."""
    pairs = spec_cases.word_pairs()
    assert len(pairs) >= 16, pairs
    assert sum(p[2] for p in pairs) >= 4
    for instr, word, illegal, where in pairs:
        src = at_legal_pc(instr)
        if illegal:
            with pytest.raises(asm.AsmError) as e:
                asm.assemble(src)
            assert [f.check for f in e.value.findings] == ["illegal"], where
            prog = asm.assemble(src, allow={"illegal"})
            assert prog.checks == {"illegal"}
        else:
            prog = asm.assemble(src)
        assert prog.words[-1] == word, f"{where}: {instr} -> 0x{prog.words[-1]:08X}, guide 0x{word:08X}"
        text, notes = asm.disasm(word, len(prog.words) - 1)
        assert norm(text) == norm(instr), where
        assert any(n.startswith("illegal") for n in notes) == illegal, where


def _operand_text(name, idx):
    return name if name in BANK else f"{name}[{idx}]"


def legal_texts(rng, with_idx=True):
    """Every legal combination of every data and ALU instruction from the
    yaml (the test's own enumeration), with random indices: (mnemonic, ops,
    indices, relu, text)."""
    out = []
    for name, b in Y["instructions"].items():
        if b["format"] == "control":
            continue
        for e in b["legal"]:
            fields = [f for f in ("dst", "src0", "src1", "src2") if f in e]
            for combo in itertools.product(*(e[f] for f in fields)):
                ops = dict(zip(fields, combo))
                srcs = [ops[f] for f in ("src0", "src1") if f in ops]
                if "one_bank_operand" in b.get("constraints", []) and sum(s in BANK for s in srcs) > 1:
                    continue
                if "one_read_per_srf" in b.get("constraints", []) and len(srcs) == 2 \
                        and srcs[0] == srcs[1] and srcs[0].startswith("SRF"):
                    continue
                for relu in ((0, 1) if b.get("relu") == "allowed" else (0,)):
                    idx = {f: rng.randrange(8) for f in fields}
                    if "src2" in ops and ops["src1"] not in BANK:
                        idx["src2"] = idx["src1"]          # [TOP-ISA-20]
                    mnem = name + ("(RELU)" if relu else "")
                    text = f"{mnem} " + ", ".join(_operand_text(ops[f], idx[f]) for f in fields)
                    out.append((name, ops, idx, relu, text))
    return out


def test_asm_zero_fill(rng):
    """[TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16]: unused bits,
    bank index fields, SRC2, R of FILL and A as the encoding rules say."""
    cases = legal_texts(rng)
    # ADD 40 + MUL 32 + MAD 32 + MAC 16 + MOV 20 x 2 + FILL 4
    assert len(cases) == 40 + 32 + 32 + 16 + 40 + 4
    for name, ops, idx, relu, text in cases:
        w = asm.assemble(text).words[0]
        fmt = Y["instructions"][name]["format"]
        assert w & unused(fmt) == 0, text
        assert fld(w, fmt, "opcode") == Y["instructions"][name]["opcode"]
        for f in ("dst", "src0", "src1", "src2"):
            if f in ops:
                assert fld(w, fmt, f) == CODES[ops[f]], (text, f)
        for f in ("dst", "src0"):
            want = 0 if ops[f] in BANK else idx[f]
            assert fld(w, fmt, f + "_idx") == want, (text, f)
        if fmt == "data":
            assert fld(w, fmt, "relu") == (relu if name == "MOV" else 0), text
            continue
        if name == "MAD":
            assert fld(w, fmt, "src1_idx") == idx["src2"], text      # [TOP-ISA-20]
        else:
            assert fld(w, fmt, "src1_idx") == (0 if ops["src1"] in BANK else idx["src1"]), text
        assert fld(w, fmt, "src2") == {"ADD": 0, "MUL": 0, "MAC": 1, "MAD": 3}[name], text
        assert fld(w, fmt, "aam") == 0
    for text, imm0, imm1 in (("NOP 7", 7, 0), ("EXIT", 0, 0)):
        w = asm.assemble(text).words[0]
        assert w & unused("control") == 0
        assert (fld(w, "control", "imm0"), fld(w, "control", "imm1")) == (imm0, imm1)


def test_asm_mac_src2(rng):
    """[TOP-ISA-1], [TOP-ISA-10]: the guide's MAC word; every MAC has SRC2 = 1."""
    assert asm.assemble("MAC GRF_B[0], EVEN_BANK, SRF_M[0]").words == [0xB3110000]
    macs = [c for c in legal_texts(rng) if c[0] == "MAC"]
    assert len(macs) == 16
    for _, _, _, _, text in macs:
        assert fld(asm.assemble(text).words[0], "alu", "src2") == CODES["GRF_B"], text


def test_asm_mad_index():
    """[TOP-ISA-20]: equal indices accepted, unequal rejected; a bank src1
    puts j in SRC1#."""
    for k in range(8):
        w = asm.assemble(f"MAD GRF_A[0], GRF_A[1], SRF_M[{k}], SRF_A[{k}]").words[0]
        assert fld(w, "alu", "src1_idx") == k
        w = asm.assemble(f"MAD GRF_B[2], EVEN_BANK, GRF_B[{k}], SRF_A[{k}]").words[0]
        assert fld(w, "alu", "src1_idx") == k
    for bad in ("MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[3]",
                "MAD GRF_A[0], EVEN_BANK, GRF_A[4], SRF_A[5]"):
        with pytest.raises(asm.AsmError) as e:
            asm.assemble(bad)
        f, = e.value.findings
        assert (f.check, f.rule, f.line) == ("mad-index", "TOP-ISA-20", 1)
    for j in range(8):
        for bank, src0 in (("EVEN_BANK", "GRF_B[1]"), ("ODD_BANK", "GRF_A[6]")):
            w = asm.assemble(f"MAD GRF_A[0], {src0}, {bank}, SRF_A[{j}]").words[0]
            assert fld(w, "alu", "src1_idx") == j
            assert fld(w, "alu", "src1") == CODES[bank]


def test_asm_roundtrip(rng):
    """[TOP-ISA-1]: random legal instructions, text -> word -> text and
    word -> text -> word."""
    pool = legal_texts(rng)
    for _ in range(3000):
        _, _, _, _, text = rng.choice(pool)
        if rng.random() < 0.1:
            text = rng.choice([f"NOP {rng.randrange(256)}", "EXIT"])
        w = asm.assemble(text).words[0]
        back, notes = asm.disasm(w, 0)
        assert back == text and notes == [], (text, back)
        assert asm.assemble(back).words[0] == w
    for _ in range(200):            # JUMPs, at their own PC
        pc = rng.randrange(1, 32)
        imm1 = rng.choice([0, 1, 2, 2047, rng.randrange(2048)])
        text = f"JUMP -{rng.randint(1, pc)}, {imm1}"
        prog = asm.assemble("NOP 1\n" * pc + text)
        back, notes = asm.disasm(prog.words[-1], pc)
        assert back == text and notes == []


ERRORS = [
    # (bad line, check, rule)
    ("FOO GRF_A[0], GRF_A[1]", "name", "name"),
    ("mov GRF_A[0], GRF_A[1]", "name", "name"),
    ("MOV GRF_C[0], GRF_A[1]", "name", "name"),
    ("MOV GRF_A[0] GRF_A[1]", "syntax", "syntax"),
    ("ADD GRF_A[0], GRF_A[1]", "syntax", "syntax"),
    ("JUMP 1, 1", "syntax", "syntax"),
    ("NOP", "syntax", "syntax"),
    ("MOV GRF_A[8], GRF_A[1]", "index", "index"),
    ("MOV GRF_A[0], GRF_A", "index", "index"),
    ("MOV GRF_A[0], EVEN_BANK[0]", "index", "TOP-ISA-9"),
    ("NOP 256", "imm", "imm"),
    ("JUMP -256, 1", "imm", "imm"),
    ("JUMP -1, 2048", "imm", "imm"),
    ("FILL(RELU) GRF_A[0], EVEN_BANK", "relu", "TOP-ISA-16"),
    ("ADD(RELU) GRF_A[0], GRF_A[1], GRF_A[2]", "relu", "TOP-ISA-30"),
    ("MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[3]", "mad-index", "TOP-ISA-20"),
    # illegal classes of [TOP-ISA-2]
    ("MOV GRF_B[0], EVEN_BANK", "illegal", "TOP-ISA-15"),      # crossed bank pair
    ("MOV ODD_BANK, GRF_A[0]", "illegal", "TOP-ISA-15"),
    ("MOV SRF_M[0], EVEN_BANK", "illegal", "TOP-ISA-15"),      # bank <-> SRF
    ("MOV EVEN_BANK, ODD_BANK", "illegal", "TOP-ISA-15"),      # bank -> bank
    ("ADD GRF_A[0], EVEN_BANK, ODD_BANK", "illegal", "TOP-ARCH-7"),   # two banks
    ("MUL GRF_A[0], EVEN_BANK, EVEN_BANK", "illegal", "TOP-ARCH-7"),
    ("ADD GRF_A[0], SRF_A[0], SRF_A[1]", "illegal", "TOP-ISA-17"),    # SRF_A twice
    ("ADD GRF_A[0], SRF_M[0], GRF_A[1]", "illegal", "TOP-ISA-17"),    # SRF_M in ADD
    ("ADD SRF_A[0], GRF_A[0], GRF_A[1]", "illegal", "TOP-ISA-17"),
    ("MUL GRF_A[0], SRF_M[0], GRF_A[1]", "illegal", "TOP-ISA-18"),
    ("MAC GRF_A[0], GRF_A[1], EVEN_BANK", "illegal", "TOP-ISA-21"),   # MAC into GRF_A
    ("MAD GRF_A[0], EVEN_BANK, SRF_M[2], GRF_B[2]", "illegal", "TOP-ISA-23"),  # SRC2 not SRF_A
    ("MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_M[2]", "illegal", "TOP-ISA-23"),
    ("FILL GRF_A[0], GRF_B[1]", "illegal", "TOP-ISA-16"),      # FILL between registers
    ("FILL SRF_M[0], EVEN_BANK", "illegal", "TOP-ISA-16"),
    ("JUMP -3, 1", "ISA-14", "TOP-ISA-14"),                    # IMM0 > PC (PC 2)
    ("JUMP -0, 1", "ISA-14", "TOP-ISA-14"),                    # IMM0 = 0
]


@pytest.mark.parametrize("line,check,rule", ERRORS, ids=[e[0] for e in ERRORS])
def test_asm_errors(line, check, rule):
    """[TOP-ISA-2], [TOP-ISA-14] to [TOP-ISA-18], [TOP-ISA-21], [TOP-ISA-23],
    [TOP-ARCH-7]: each bad line, placed on line 4 at PC 2, is rejected with
    its line and rule, and nothing else is reported."""
    src = "NOP 1\n; a comment line\nNOP 1\n" + line + "   ; the bad line\nEXIT\n"
    with pytest.raises(asm.AsmError) as e:
        asm.assemble(src)
    assert [(f.check, f.rule, f.line) for f in e.value.findings] == [(check, rule, 4)], str(e.value)
    assert str(e.value).startswith(f"line 4: {rule}: ")


def test_asm_errors_length():
    """A program longer than the CRF's 32 entries: 32 lines pass, 33 don't."""
    asm.assemble("NOP 1\n" * 31 + "EXIT\n")
    with pytest.raises(asm.AsmError) as e:
        asm.assemble("; header\n" + "NOP 1\n" * 32 + "EXIT\n")
    assert [(f.check, f.line) for f in e.value.findings] == [("length", 34)]


def test_asm_raw_and_fields():
    """[TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-25]: `.word` and
    encode() place exactly the bits asked for and report the non-zero
    ignored fields."""
    # .word: the guide's three MAC words (SRC2 = 1, 0, 7) all assemble; the two
    # the assembler wouldn't write are noted.
    prog = asm.assemble(".word 0xB3110000\n.word 0xB3100000\n.word 0xB3170000\n")
    assert prog.words == [0xB3110000, 0xB3100000, 0xB3170000]
    assert 0 not in prog.notes
    assert prog.notes[1] == ["ignored field src2 = 0 (the assembler writes 1)"]
    assert prog.notes[2] == ["ignored field src2 = 7 (the assembler writes 1)"]
    assert asm.encode("MAC", dst="GRF_B", dst_idx=0, src0="EVEN_BANK", src1="SRF_M", src2=7) == 0xB3170000
    # a bank operand's index ([TOP-ISA-9]), MAD's SRC1# with a bank is not ignored
    w = asm.encode("MOV", dst="GRF_A", dst_idx=3, src0="EVEN_BANK", src0_idx=5)
    assert w == asm.assemble("MOV GRF_A[3], EVEN_BANK").words[0] | (5 << 4)
    assert isa.nonzero_ignored(w) == ["ignored field src0_idx = 5 (the assembler writes 0)"]
    w = asm.encode("MAD", dst="GRF_A", src0="GRF_B", src0_idx=1, src1="EVEN_BANK", src1_idx=5, src2="SRF_A")
    assert w == 0xA0630015 and isa.nonzero_ignored(w) == []
    # [TOP-ISA-25]: NOP's IMM1 and EXIT's IMMs
    w = asm.encode("NOP", imm0=2, imm1=5)
    assert w == (2 << 11) | 5 and isa.nonzero_ignored(w) == ["ignored field imm1 = 5 (the assembler writes 0)"]
    w = asm.encode("EXIT", imm0=1, imm1=2)
    assert len(isa.nonzero_ignored(w)) == 2 and isa.legality(w, 0)[0]
    # R of FILL, unused bits, A = 1, a reserved code
    w = asm.encode("FILL", dst="GRF_A", src0="EVEN_BANK", relu=1)
    assert w == 0x51001000 and isa.nonzero_ignored(w) == ["ignored field relu = 1 (the assembler writes 0)"]
    w = asm.encode("ADD", dst="GRF_A", src0="GRF_A", src1="GRF_B", unused=1 << 3)
    assert w & (1 << 3) and isa.nonzero_ignored(w) == ["unused bits set: 0x00000008"]
    assert asm.encode("ADD", dst=0, src0=0, src1=1, aam=1) & (1 << 15)
    assert asm.encode("MOV", dst=7, src0=0) >> 25 & 7 == 7
    with pytest.raises(ValueError):
        asm.encode("ADD", unused=1 << 15)          # bit 15 is A, a field
    with pytest.raises(ValueError):
        asm.encode("MOV", src1="GRF_A")            # no SRC1 in the data format
    # an illegal .word is an `illegal` finding like any other
    with pytest.raises(asm.AsmError) as e:
        asm.assemble(".word 0x30000000")           # reserved opcode 3
    assert [f.check for f in e.value.findings] == ["illegal"]
    assert asm.assemble(".word 0x30000000", allow={"illegal"}).words == [0x30000000]
    assert asm.disasm(0x30000000)[0] == ".word 0x30000000"
