"""The bankside ISA as Python tables, read from the yaml at import. Owner: DV.

`src/top/doc/bankside_isa.yaml` is the source of truth for the encoding. This
module reads it where it is, every time it is imported: no copy and no
generated file (src/top/dv/unit_testplan.md, "Layout"). Nothing about the
encoding is written here by hand except what the yaml states only in words:

- the meaning of the two named `constraints` (one_bank_operand,
  one_read_per_srf) and of `v1_illegal: [aam_set]`; an unknown name in the
  yaml raises at import, so a new rule can't be skipped silently;
- [TOP-ISA-9]: an index field whose operand is a bank is ignored, except
  MAD's src1_idx (the yaml's `src2_idx: src1_idx`, [TOP-ISA-20]);
- [TOP-ISA-26]: the yaml's `illegal_when: imm0 == 0 or imm0 > pc` for JUMP,
  checked against that exact text.

Used by asm.py (the assembler) and, from #114, by the reference model's
decode.
"""
from dataclasses import dataclass, field
from pathlib import Path
import itertools

import yaml

YAML_PATH = Path(__file__).resolve().parents[2] / "doc" / "bankside_isa.yaml"

with open(YAML_PATH, encoding="utf-8") as _f:
    RAW = yaml.safe_load(_f)

WIDTH = RAW["instruction_width"]
WORD_MASK = (1 << WIDTH) - 1

# Formats: name -> {field: (msb, lsb)}
FORMATS = {
    fmt: {name: tuple(rng) for name, rng in body["fields"].items()}
    for fmt, body in RAW["formats"].items()
}


def field_mask(msb, lsb):
    return ((1 << (msb - lsb + 1)) - 1) << lsb


def used_mask(fmt):
    """The bits the format's fields cover."""
    m = 0
    for msb, lsb in FORMATS[fmt].values():
        m |= field_mask(msb, lsb)
    return m


def unused_mask(fmt):
    """The bits no field of the format covers ([TOP-ISA-1])."""
    return WORD_MASK & ~used_mask(fmt)


def get(word, fmt, name):
    msb, lsb = FORMATS[fmt][name]
    return (word >> lsb) & ((1 << (msb - lsb + 1)) - 1)


def put(word, fmt, name, value):
    msb, lsb = FORMATS[fmt][name]
    width = msb - lsb + 1
    if not 0 <= value < (1 << width):
        raise ValueError(f"{name}={value} doesn't fit in bits {msb}-{lsb}")
    return (word & ~field_mask(msb, lsb)) | (value << lsb)


# Operands: name -> code, code -> name, kinds.
OPERANDS = {name: body["code"] for name, body in RAW["operands"].items()}
OPERAND_NAMES = {code: name for name, code in OPERANDS.items()}
OPERAND_KIND = {name: body["kind"] for name, body in RAW["operands"].items()}
OPERAND_ENTRIES = {name: body.get("entries") for name, body in RAW["operands"].items()}
_code_bits = FORMATS["alu"]["dst"][0] - FORMATS["alu"]["dst"][1] + 1
RESERVED_OPERAND_CODES = sorted(set(range(1 << _code_bits)) - set(OPERAND_NAMES))
BANKS = [n for n, k in OPERAND_KIND.items() if k == "bank"]
SRFS = [n for n, k in OPERAND_KIND.items() if k == "srf"]
GRFS = [n for n, k in OPERAND_KIND.items() if k == "grf"]


def is_bank(name):
    return OPERAND_KIND.get(name) == "bank"


# Instructions.
_KNOWN_CONSTRAINTS = {"one_bank_operand", "one_read_per_srf"}
_KNOWN_V1_ILLEGAL = {"aam_set"}
_JUMP_RULE = "imm0 == 0 or imm0 > pc"


@dataclass
class Instr:
    name: str
    opcode: int
    format: str
    slots: object
    legal: list = field(default_factory=list)     # list of {field: [operand names]}
    constraints: list = field(default_factory=list)
    ignored: list = field(default_factory=list)   # control fields ignored ([TOP-ISA-25])
    src2_ignored: bool = False                    # [TOP-ISA-10]
    relu: str | None = None                       # "allowed", "ignored", None
    src2_idx: str | None = None                   # MAD: "src1_idx" ([TOP-ISA-20])
    illegal_when: str | None = None

    @property
    def operand_fields(self):
        """The operand fields this instruction uses, in DST, SRC0, SRC1, SRC2
        order (the assembler's operand order)."""
        names = set()
        for entry in self.legal:
            names |= set(entry)
        return [f for f in ("dst", "src0", "src1", "src2") if f in names]


INSTRS = {}
for _name, _body in RAW["instructions"].items():
    for _c in _body.get("constraints", []):
        if _c not in _KNOWN_CONSTRAINTS:
            raise ValueError(f"yaml: {_name} names unknown constraint {_c!r}")
    if "illegal_when" in _body and _body["illegal_when"] != _JUMP_RULE:
        raise ValueError(f"yaml: {_name} illegal_when changed: {_body['illegal_when']!r}")
    INSTRS[_name] = Instr(
        name=_name,
        opcode=_body["opcode"],
        format=_body["format"],
        slots=_body["slots"],
        legal=_body.get("legal", []),
        constraints=_body.get("constraints", []),
        ignored=_body.get("ignored", []),
        src2_ignored=_body.get("src2") == "ignored",
        relu=_body.get("relu"),
        src2_idx=_body.get("src2_idx"),
        illegal_when=_body.get("illegal_when"),
    )
for _v in RAW.get("v1_illegal", []):
    if _v not in _KNOWN_V1_ILLEGAL:
        raise ValueError(f"yaml: unknown v1_illegal entry {_v!r}")
for _c in RAW.get("constraints", {}):
    if _c not in _KNOWN_CONSTRAINTS:
        raise ValueError(f"yaml: unknown constraint {_c!r}")

OPCODES = {name: ins.opcode for name, ins in INSTRS.items()}
OPCODE_NAMES = {ins.opcode: name for name, ins in INSTRS.items()}
_op_bits = FORMATS["control"]["opcode"][0] - FORMATS["control"]["opcode"][1] + 1
RESERVED_OPCODES = sorted(set(range(1 << _op_bits)) - set(OPCODE_NAMES))
AAM_ILLEGAL = "aam_set" in RAW.get("v1_illegal", [])

# The spec rule each instruction's operand list comes from, for messages.
RULE_OF = {"MOV": "TOP-ISA-15", "FILL": "TOP-ISA-16", "ADD": "TOP-ISA-17",
           "MUL": "TOP-ISA-18", "MAD": "TOP-ISA-19", "MAC": "TOP-ISA-21"}


def _constraint_ok(cname, ops):
    """ops: {field: operand name}. The yaml states the constraints in words:
    one_bank_operand: at most one of the sources is a bank; one_read_per_srf:
    each SRF file is read at most once."""
    sources = [ops[f] for f in ("src0", "src1", "src2") if f in ops]
    if cname == "one_bank_operand":
        return sum(is_bank(s) for s in sources) <= 1
    if cname == "one_read_per_srf":
        return all(sources.count(s) <= 1 for s in SRFS)
    raise ValueError(cname)


def combination_ok(name, ops):
    """Whether the operand names `ops` ({field: name}, the fields the
    instruction's `legal` entries name) are a legal combination of `name`.
    Returns (ok, rule) with the rule broken, or (True, None)."""
    ins = INSTRS[name]
    for entry in ins.legal:
        if all(ops.get(f) in allowed for f, allowed in entry.items()):
            for c in ins.constraints:
                if not _constraint_ok(c, ops):
                    return False, ("TOP-ARCH-7" if c == "one_bank_operand" else RULE_OF[name])
            return True, None
    if name == "MAD" and ops.get("src2") not in (None, "SRF_A"):
        return False, "TOP-ISA-23"
    return False, RULE_OF[name]


def legal_combinations(name):
    """Every legal {field: operand} combination of `name`, from the yaml."""
    ins = INSTRS[name]
    out = []
    seen = set()
    for entry in ins.legal:
        fields = list(entry)
        for values in itertools.product(*(entry[f] for f in fields)):
            ops = dict(zip(fields, values))
            key = tuple(sorted(ops.items()))
            if key in seen:
                continue
            if all(_constraint_ok(c, ops) for c in ins.constraints):
                seen.add(key)
                out.append(ops)
    return out


@dataclass
class Decoded:
    word: int
    name: str | None            # None: reserved opcode
    format: str | None
    fields: dict                # every field of the format, raw values
    ops: dict                   # operand fields the instruction uses: name or None (reserved code)


def decode(word):
    opcode = (word >> FORMATS["control"]["opcode"][1]) & ((1 << _op_bits) - 1)
    name = OPCODE_NAMES.get(opcode)
    if name is None:
        return Decoded(word, None, None, {"opcode": opcode}, {})
    ins = INSTRS[name]
    fields = {f: get(word, ins.format, f) for f in FORMATS[ins.format]}
    ops = {f: OPERAND_NAMES.get(fields[f]) for f in ins.operand_fields}
    return Decoded(word, name, ins.format, fields, ops)


def legality(word, pc=None):
    """Whether `word` is legal ([TOP-ISA-2]). Returns (legal, rule, reason).
    For a JUMP the verdict depends on its PC ([TOP-ISA-26]); with pc=None
    a JUMP is judged on its operands alone (always legal there)."""
    d = decode(word)
    if d.name is None:
        return False, "TOP-ISA-2", f"reserved opcode {d.fields['opcode']}"
    ins = INSTRS[d.name]
    if ins.illegal_when is not None:
        imm0 = d.fields["imm0"]
        if pc is not None and (imm0 == 0 or imm0 > pc):
            return False, "TOP-ISA-26", f"JUMP IMM0 = {imm0} at PC {pc} (needs 1 to PC)"
        return True, None, ""
    if ins.format == "control":
        return True, None, ""
    for f, n in d.ops.items():
        if n is None:
            rule = "TOP-ISA-23" if (d.name == "MAD" and f == "src2") else "TOP-ISA-2"
            return False, rule, f"reserved operand code {d.fields[f]} in {f}"
    if ins.format == "alu" and AAM_ILLEGAL and d.fields["aam"]:
        return False, "TOP-ISA-2", "A = 1 (no AAM in v1)"
    ok, rule = combination_ok(d.name, d.ops)
    if not ok:
        desc = ", ".join(f"{f}={n}" for f, n in d.ops.items())
        return False, rule, f"{d.name} {desc} is not a legal combination"
    return True, None, ""


def ignored_fields(d):
    """The fields of decoded word `d` that the instruction ignores, with the
    value the assembler writes in each: {field: value}. Unused bits are not
    fields; see unused_mask()."""
    if d.name is None:
        return {}
    ins = INSTRS[d.name]
    out = {}
    if ins.format == "control":
        for f in ins.ignored:
            out[f] = 0
        return out
    # [TOP-ISA-9]: a bank operand's index field, except MAD's src1_idx.
    for f in ("dst", "src0", "src1"):
        if f in d.ops and is_bank(d.ops[f] or ""):
            if not (f == "src1" and ins.src2_idx == "src1_idx"):
                out[f + "_idx"] = 0
    # [TOP-ISA-10]: SRC2 of ADD, MUL, MAC. The assembler writes GRF_B into
    # MAC's ([TOP-ISA-1]), 0 into the others'.
    if ins.format == "alu" and ins.src2_ignored:
        out["src2"] = OPERANDS["GRF_B"] if d.name == "MAC" else 0
    # R of FILL ([TOP-ISA-16]).
    if ins.relu == "ignored":
        out["relu"] = 0
    return out


def nonzero_ignored(word):
    """Notes for each ignored field or unused bit of `word` that isn't what
    the assembler writes: a list of strings."""
    d = decode(word)
    if d.name is None:
        return []
    notes = []
    for f, want in ignored_fields(d).items():
        if d.fields[f] != want:
            notes.append(f"ignored field {f} = {d.fields[f]} (the assembler writes {want})")
    extra = word & unused_mask(d.format)
    if extra:
        notes.append(f"unused bits set: 0x{extra:08X}")
    return notes


def slots(word):
    """Issue slots the word takes when it is the instruction issued: NOP
    IMM0 (0 counts 1, [TOP-ISA-12]), JUMP 0 ([TOP-ISA-4]), others 1;
    an illegal word 1 ([TOP-ISA-24])."""
    d = decode(word)
    if d.name is None:
        return 1
    s = INSTRS[d.name].slots
    if s == "imm0":
        return max(d.fields["imm0"], 1)
    return s
