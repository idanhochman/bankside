"""isa.py against the yaml and the programmer's guide. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_isa.py: the tables against the yaml".
Every expectation here is read by the test itself, from the yaml (with its
own PyYAML load) or from the guide's text, never from isa.py.
"""
import itertools
import re

import yaml

import isa
import spec_cases

with open(isa.YAML_PATH, encoding="utf-8") as _f:
    Y = yaml.safe_load(_f)

CODES = {n: b["code"] for n, b in Y["operands"].items()}
NAME_OF = {c: n for n, c in CODES.items()}
BANK = {n for n, b in Y["operands"].items() if b["kind"] == "bank"}


def bits(msb, lsb):
    return sum(1 << b for b in range(lsb, msb + 1))


def test_isa_formats():
    """[TOP-ISA-1]: every field's range is the yaml's; unused bits are the
    exact complement of the fields; no two fields overlap."""
    assert set(isa.FORMATS) == set(Y["formats"])
    for fmt, body in Y["formats"].items():
        want = {k: tuple(v) for k, v in body["fields"].items()}
        assert isa.FORMATS[fmt] == want, fmt
        covered = 0
        for msb, lsb in want.values():
            m = bits(msb, lsb)
            assert covered & m == 0, f"{fmt}: overlapping fields"
            covered |= m
        assert isa.unused_mask(fmt) == 0xFFFFFFFF & ~covered, fmt
        # put/get place a field exactly in its bits
        for name, (msb, lsb) in want.items():
            top = (1 << (msb - lsb + 1)) - 1
            assert isa.put(0, fmt, name, top) == bits(msb, lsb), (fmt, name)
            assert isa.get(0xFFFFFFFF, fmt, name) == top


def test_isa_codes():
    """[TOP-ISA-2]: opcodes and operand codes against the yaml and the
    guide's table; reserved opcodes 3, 6, 7, 12-15 and operand codes 6, 7."""
    yaml_ops = {b["opcode"]: n for n, b in Y["instructions"].items()}
    guide_ops, guide_codes, res_ops, res_codes = spec_cases.opcode_table()
    assert isa.OPCODE_NAMES == yaml_ops == guide_ops
    assert isa.OPERAND_NAMES == NAME_OF == guide_codes

    def expand(cell):          # "3, 6, 7, 12–15" -> [3, 6, 7, 12, 13, 14, 15]
        out = []
        for part in cell.replace("–", "-").split(","):
            a, _, b = part.strip().partition("-")
            out += list(range(int(a), int(b or a) + 1))
        return out

    assert isa.RESERVED_OPCODES == expand(res_ops) == [3, 6, 7, 12, 13, 14, 15]
    assert isa.RESERVED_OPERAND_CODES == expand(res_codes) == [6, 7]
    for op in isa.RESERVED_OPCODES:
        assert not isa.legality(op << 28, pc=31)[0]


def test_legal_counts():
    """[TOP-ISA-22], [TOP-ARCH-7]: the counts the guide states."""
    stated = spec_cases.stated_counts()
    assert stated == {"ADD": 40, "MUL": 32, "MAC": 16, "MAD": 32, "MOV": 20, "FILL": 4}
    for op, n in stated.items():
        assert len(isa.legal_combinations(op)) == n, op


def second_evaluator(word, pc):
    """Legality written here from the yaml's `legal`, `constraints`,
    `v1_illegal`, the JUMP rule and the prose of [TOP-ISA-10] (ADD, MUL, MAC
    ignore SRC2) and [TOP-ISA-23] (MAD's SRC2 must be SRF_A). It builds the
    set of legal operand tuples per opcode by brute force, unlike isa.py."""
    op = word >> 28
    entry = {b["opcode"]: (n, b) for n, b in Y["instructions"].items()}.get(op)
    if entry is None:
        return False
    name, b = entry
    if b["format"] == "control":
        if name == "JUMP":
            imm0 = (word >> 11) & 0xFF
            return 1 <= imm0 <= pc
        return True
    dst, s0, s1, s2 = (word >> 25) & 7, (word >> 22) & 7, (word >> 19) & 7, (word >> 16) & 7
    if b["format"] == "alu" and (word >> 15) & 1 and "aam_set" in Y["v1_illegal"]:
        return False
    return (dst, s0, s1, s2) in LEGAL_SETS[name] if b["format"] == "alu" else (dst, s0) in LEGAL_SETS[name]


def _build_legal_sets():
    out = {}
    for name, b in Y["instructions"].items():
        if b["format"] == "control":
            continue
        s = set()
        for e in b["legal"]:
            if b["format"] == "data":
                for d, a in itertools.product(e["dst"], e["src0"]):
                    s.add((CODES[d], CODES[a]))
                continue
            s2s = [CODES[x] for x in e["src2"]] if "src2" in e else range(8)   # [TOP-ISA-10]
            for d, a, c in itertools.product(e["dst"], e["src0"], e["src1"]):
                nbank = (a in BANK) + (c in BANK)
                if "one_bank_operand" in b.get("constraints", []) and nbank > 1:
                    continue
                if "one_read_per_srf" in b.get("constraints", []) and a == c and a.startswith("SRF"):
                    continue
                for x in s2s:
                    s.add((CODES[d], CODES[a], CODES[c], x))
        out[name] = s
    assert all(x == CODES["SRF_A"] for (_, _, _, x) in out["MAD"])        # [TOP-ISA-23]
    return out


LEGAL_SETS = _build_legal_sets()


def test_legality_exhaustive(rng):
    """[TOP-ISA-2], [TOP-ISA-10], [TOP-ISA-23], [TOP-ARCH-1], [TOP-ARCH-7]:
    every opcode x DST x SRC0 x SRC1 x SRC2 x A (131072 words), with random
    values in every bit outside those fields, agrees with the second
    evaluator."""
    n = disagree = 0
    for op, dst, s0, s1, s2, a in itertools.product(range(16), range(8), range(8),
                                                    range(8), range(8), range(2)):
        core = (op << 28) | (dst << 25) | (s0 << 22) | (s1 << 19) | (s2 << 16) | (a << 15)
        noise = rng.getrandbits(32) & 0x00007FFF          # bits 14-0: indices, R, unused
        word = core | noise
        pc = rng.randrange(32)
        got = isa.legality(word, pc)[0]
        want = second_evaluator(word, pc)
        n += 1
        if got != want:
            disagree += 1
            assert got == want, f"0x{word:08X} at PC {pc}: isa says {got}, evaluator {want}"
    assert n == 131072 and disagree == 0


def test_jump_legality_by_pc():
    """[TOP-ISA-14], [TOP-ISA-26]: illegal exactly when IMM0 = 0 or IMM0 > PC."""
    for pc in range(32):
        for imm0 in range(256):
            word = (1 << 28) | (imm0 << 11) | 5
            legal, rule, _ = isa.legality(word, pc)
            assert legal == (1 <= imm0 <= pc), (pc, imm0)
            if not legal:
                assert rule == "TOP-ISA-26"
    assert not any(isa.legality((1 << 28) | (i << 11) | 1, 0)[0] for i in range(256))


def test_control_ignored_fields(rng):
    """[TOP-ISA-25], [TOP-ISA-1]: NOP with any IMM1, EXIT with any IMM0 and
    IMM1, anything in bits 27-19: legal. A JUMP's verdict doesn't change
    with bits 27-19."""
    for _ in range(4000):
        hi = rng.getrandbits(9) << 19
        imm0, imm1 = rng.getrandbits(8), rng.getrandbits(11)
        assert isa.legality((0 << 28) | hi | (imm0 << 11) | imm1, rng.randrange(32))[0]
        assert isa.legality((2 << 28) | hi | (imm0 << 11) | imm1, rng.randrange(32))[0]
        pc = rng.randrange(32)
        j = (1 << 28) | (imm0 << 11) | imm1
        assert isa.legality(j | hi, pc)[0] == isa.legality(j, pc)[0]
    # isa names the ignored control fields as the yaml does
    assert isa.INSTRS["NOP"].ignored == Y["instructions"]["NOP"]["ignored"] == ["imm1"]
    assert isa.INSTRS["EXIT"].ignored == Y["instructions"]["EXIT"]["ignored"] == ["imm0", "imm1"]
    assert re.fullmatch(r"imm0 == 0 or imm0 > pc", Y["instructions"]["JUMP"]["illegal_when"])
