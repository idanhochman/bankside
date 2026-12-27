"""Unit tests of the ANEMOS translator and the host streams (#118). Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_translate.py". Runs in CI (no
ANEMOS needed). Expected values come from the spec: the field table and the
rules of "ANEMOS kernel translation (VER-2)" (src/top/dv/README.md), the
guide's worked translations and layout table (read from the text), ANEMOS's
timing table (theory of operation) with the probe values of #116/#147, and
the assembler, the probes' ANEMOS encoder and the probes' ANEMOS control
model as independent references for words and control flow.
"""
import random

import pytest

import asm
import isa
import anemos_stream as ast
import anemos_translate as at
import compare as cp
import spec_cases
from harness import Harness
from model import Model
from anemos_util import (bank_rules, ctrl_run, enc, kernel, random_instr, random_kernel,
                         regs_all, tight_kernel, with_pool)

GUIDE_FIELD = {"OPCODE": "opcode", "DST": "dst", "SRC0": "src0", "SRC1": "src1", "SRC2": "src2",
               "A": "bit15", "R": "bit15", "DST#": "dst_idx", "SRC0#": "src0_idx",
               "SRC1#": "src1_idx", "IMM0": "imm0", "IMM1": "imm1"}


def test_tr_layout():
    """The translator's ANEMOS field positions are the guide's table's."""
    for g, (msb, lsb) in spec_cases.anemos_layout().items():
        assert at.A_FIELDS[GUIDE_FIELD[g]] == (msb, lsb), g


def test_tr_guide_words():
    """The guide's worked translations, read from the text."""
    rows = spec_cases.anemos_translations()
    for text, aw, bw in rows:
        w, reasons = at.translate_word(aw)
        assert w == bw, f"{text}: 0x{aw:08X} -> 0x{w:08X}, the guide says 0x{bw:08X}"
        assert not reasons, (text, reasons)
        assert enc(text) == aw, f"{text}: the probes' encoder gives 0x{enc(text):08X}"
        assert asm.assemble(text, allow={"ISA-14"}).words == [bw]   # JUMP -3 alone: PC 0


def _a_word(op, codes, idx, bit15, src2=0, extra_src1=0):
    """An ANEMOS word built bit by bit from the guide's layout numbers."""
    L = spec_cases.anemos_layout()
    w = isa.OPCODES[op] << L["OPCODE"][1]
    for f, c in codes.items():
        w |= c << L[f][1]
    for f, v in idx.items():
        w |= v << L[f][1]
    return w | bit15 << 15 | src2 << L["SRC2"][1] | extra_src1


def test_tr_fields(rng):
    """Each row of the field table, on random words of every data and ALU
    instruction: OPCODE and operand codes copied, R moved 15 -> 12, indices
    <= 7 copied into the 3-bit fields (an index above 7 is a reason), SRC1#
    of MOV and FILL 0, A copied; every other bit 0."""
    for _ in range(400):
        op = rng.choice(["MOV", "FILL", "ADD", "MUL", "MAD", "MAC"])
        combo = rng.choice(isa.legal_combinations(op))
        codes = {f.upper(): isa.OPERANDS[combo[f]] for f in ("dst", "src0", "src1") if f in combo}
        idx = {k: rng.randrange(8) if rng.random() < 0.9 else rng.randrange(8, 32)
               for k in ("DST#", "SRC0#", "SRC1#")}
        bit15 = rng.getrandbits(1)
        src2 = isa.OPERANDS["SRF_A"] if op == "MAD" else rng.randrange(8)
        aw = _a_word(op, codes, idx, bit15, src2)
        w, reasons = at.translate_word(aw)
        fmt = isa.INSTRS[op].format
        assert isa.get(w, fmt, "opcode") == isa.OPCODES[op]
        for f, c in codes.items():
            assert isa.get(w, fmt, f.lower()) == c, (op, f)
        bank = {f: isa.is_bank(combo[f]) for f in ("dst", "src0", "src1") if f in combo}
        want_idx = {}
        for f in ("dst", "src0") + (("src1",) if fmt == "alu" else ()):
            used = not bank[f] or (op == "MAD" and f == "src1")
            want_idx[f] = (idx[f.upper() + "#"] & 7) if used else 0
            assert isa.get(w, fmt, f + "_idx") == want_idx[f], (op, f, hex(aw))
        big = [f for f, v in want_idx.items() if idx[f.upper() + "#"] > 7
               and (not bank[f] or (op == "MAD" and f == "src1"))]
        assert ("index>7" in {r.key for r in reasons}) == bool(big), (op, hex(aw), reasons)
        if fmt == "data":
            assert isa.get(w, fmt, "relu") == bit15
        else:
            assert isa.get(w, fmt, "aam") == bit15
            assert ("aam" in {r.key for r in reasons}) == bool(bit15)
        assert w & isa.unused_mask(fmt) == 0, f"{op}: unused bits set in 0x{w:08X}"


def test_tr_bank_index(rng):
    """A bank operand's index field written as 0 ([TOP-ISA-9]), MAD's SRC1#
    copied ([TOP-ISA-20])."""
    w, _ = at.translate_word(_a_word("MOV", {"DST": 4, "SRC0": 0}, {"DST#": 5, "SRC0#": 3, "SRC1#": 7}, 0))
    assert (isa.get(w, "data", "dst_idx"), isa.get(w, "data", "src0_idx")) == (0, 3)
    w, _ = at.translate_word(_a_word("ADD", {"DST": 0, "SRC0": 5, "SRC1": 1}, {"DST#": 2, "SRC0#": 6, "SRC1#": 4}, 0))
    assert (isa.get(w, "alu", "dst_idx"), isa.get(w, "alu", "src0_idx"), isa.get(w, "alu", "src1_idx")) == (2, 0, 4)
    w, r = at.translate_word(_a_word("MAD", {"DST": 0, "SRC0": 0, "SRC1": 4}, {"DST#": 1, "SRC0#": 2, "SRC1#": 6}, 0,
                                     src2=isa.OPERANDS["SRF_A"]))
    assert isa.get(w, "alu", "src1_idx") == 6 and not r
    w, r = at.translate_word(_a_word("MAD", {"DST": 0, "SRC0": 0, "SRC1": 4}, {"DST#": 1, "SRC0#": 2, "SRC1#": 9}, 0,
                                     src2=isa.OPERANDS["SRF_A"]))
    assert "index>7" in {x.key for x in r}, "MAD's SRC1# is used even with a bank SRC1"


def test_tr_src2(rng):
    """MAC's SRC2 set to GRF_B (1), ADD's and MUL's to 0, MAD's copied, and
    a MAD whose SRC2 isn't SRF_A not translated ([TOP-ISA-23])."""
    for op, want in (("MAC", 1), ("ADD", 0), ("MUL", 0)):
        for s2 in range(8):
            dst = 1 if op == "MAC" else 0
            w, r = at.translate_word(_a_word(op, {"DST": dst, "SRC0": 0, "SRC1": 1}, {"DST#": 1}, 0, src2=s2))
            assert isa.get(w, "alu", "src2") == want and not r, (op, s2)
    for s2 in range(8):
        w, r = at.translate_word(_a_word("MAD", {"DST": 0, "SRC0": 0, "SRC1": 1}, {}, 0, src2=s2))
        assert isa.get(w, "alu", "src2") == s2
        keys = {x.key for x in r}
        assert (keys == set()) if s2 == isa.OPERANDS["SRF_A"] else ("mad-src2" in keys), (s2, keys)


def test_tr_control_imms(rng):
    """NOP, JUMP and EXIT words copied, except NOP's IMM1 and EXIT's IMM0
    and IMM1 written as 0 ([TOP-ISA-25]), and JUMP's IMM0 replaced when
    recomputed; bits 27-19 of a control word are not fields (0)."""
    junk = rng.getrandbits(32) & 0x0FF80000          # bits 27-19: no field of the control format
    for _ in range(100):
        i0, i1 = rng.randrange(1, 256), rng.randrange(2048)
        w, r = at.translate_word((0 << 28) | junk | i0 << 11 | i1)
        assert w == i0 << 11 and not r
        w, _ = at.translate_word((1 << 28) | junk | i0 << 11 | i1)
        assert w == (1 << 28) | i0 << 11 | i1
        w, _ = at.translate_word((1 << 28) | i0 << 11 | i1, imm0=3)
        assert w == (1 << 28) | 3 << 11 | i1
        w, _ = at.translate_word((2 << 28) | junk | i0 << 11 | i1)
        assert w == 2 << 28
    assert {x.key for x in at.translate_word(0)[1]} == {"nop0"}


def test_tr_assembler_form(rng):
    """Every translated word is the word the assembler writes for the same
    instruction: random legal instructions through the probes' ANEMOS
    encoder, then the translator, against asm.assemble."""
    for _ in range(600):
        text = random_instr(rng)
        w, r = at.translate_word(enc(text))
        assert not r, (text, r)
        assert [w] == asm.assemble(text).words, f"{text}: 0x{w:08X}"
    for text in ("NOP 5", "EXIT", "MOV GRF_A[0], GRF_A[1]\nJUMP -1, 4"):
        ws = [at.translate_word(enc(t))[0] for t in text.splitlines()]
        assert ws == asm.assemble(text).words, text


# --- exclusions ---------------------------------------------------------------
NOREG = {}
EXCLUDED = [
    # (reason keys expected, lines, regs, addresses)
    ({"index>7"}, ["MOV GRF_A[1], GRF_A[9]", "EXIT"], None, None),
    ({"aam"}, ["0x%08X" % (enc("ADD GRF_A[1], GRF_A[0], GRF_A[0]") | 1 << 15), "EXIT"], None, None),
    ({"reserved-code"}, ["OP=3", "EXIT"], None, None),
    ({"reserved-code"}, ["0x%08X" % (enc("MOV GRF_A[1], GRF_A[0]") | 6 << 22), "EXIT"], None, None),
    ({"illegal"}, ["MOV GRF_B[0], EVEN_BANK", "EXIT"], None, None),
    ({"illegal"}, ["ADD GRF_A[0], EVEN_BANK, ODD_BANK", "EXIT"], None, None),
    ({"mad-src2"}, ["MAD GRF_A[0], GRF_A[1], SRF_M[2], GRF_B[2]", "EXIT"], None, None),
    ({"jump-range"}, ["MOV GRF_A[1], GRF_A[0]", "JUMP -0, 2", "EXIT"], None, None),
    ({"jump-range"}, ["MOV GRF_A[1], GRF_A[0]", "JUMP -2, 2", "EXIT"], None, None),
    ({"jump-imm1-0"}, ["MOV GRF_A[1], GRF_A[0]", "JUMP -1, 0", "EXIT"], None, None),
    ({"nop0"}, ["NOP 0", "EXIT"], None, None),
    ({"isa-6"}, ["MOV GRF_A[1], GRF_A[0]", "JUMP -1, 1", "MOV GRF_A[2], GRF_A[0]", "JUMP -3, 1", "EXIT"], None, None),
    ({"isa-6", "isa-7"}, ["MOV GRF_A[1], GRF_A[0]", "JUMP -1, 1", "JUMP -2, 1", "EXIT"], None, None),
    ({"mad-bank-grfb"}, ["MAD GRF_A[0], EVEN_BANK, GRF_B[3], SRF_A[3]", "EXIT"], None, None),
    ({"fill"}, ["FILL GRF_A[0], EVEN_BANK", "EXIT"], None, None),
    ({"too-long"}, ["MOV GRF_A[1], GRF_A[0]"] * 32 + ["EXIT"], None, None),
    ({"too-long"}, [f"MOV GRF_A[{(i + 1) % 8}], GRF_A[{i % 8}]" for i in range(31)] + ["EXIT"], None, None),
    ({"no-exit"}, ["MOV GRF_A[1], GRF_A[0]", "MOV GRF_A[2], GRF_A[0]"], None, None),
    ({"unwritten-read"}, ["MOV GRF_A[1], GRF_A[0]", "EXIT"], NOREG, None),
    ({"unwritten-read"}, ["MAC GRF_B[1], EVEN_BANK, SRF_M[0]", "EXIT"], {("SRF_M", 0): 0x3C00}, None),
    # D22: the reader 1 command after a MAC with register sources
    ({"grfb-port"}, ["MAC GRF_B[1], GRF_A[0], SRF_M[0]", "MOV ODD_BANK, GRF_B[2]", "EXIT"], None, None),
    # D26 case 0
    ({"shared-port"}, ["MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "MOV GRF_A[5], SRF_M[1]", "EXIT"], None, None),
    # case H
    ({"write-merge"}, ["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "MOV GRF_A[0], SRF_M[1]", "EXIT"], None, None),
    # case H'
    ({"write-order"}, ["ADD GRF_A[0], EVEN_BANK, GRF_A[1]", "MOV GRF_A[0], SRF_M[1]", "EXIT"], None, None),
    # D21: a store of a loaded entry on the next command
    ({"early-read"}, ["MOV GRF_A[0], EVEN_BANK", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], None, None),
    # MAD with a bank operand reads its addend at 2; the next command's MOV writes it at 1
    ({"late-read"}, ["MAD GRF_A[0], EVEN_BANK, GRF_A[1], SRF_A[1]", "MOV SRF_A[1], GRF_B[2]", "EXIT"], None, None),
    ({"bank-raw"}, ["MOV EVEN_BANK, GRF_A[0]", "NOP 2", "MOV GRF_A[1], EVEN_BANK", "EXIT"], None,
     [(5, 3), (0, 0), (0, 0), (5, 3), (0, 0)]),
]


@pytest.mark.parametrize("want,lines,regs,addrs", EXCLUDED, ids=[
    "-".join(sorted(e[0])) + f"-{i}" for i, e in enumerate(EXCLUDED)])
def test_tr_exclusions(want, lines, regs, addrs):
    """One kernel per reason, each reported by name with exactly the
    reasons it has."""
    k = kernel(f"ex-{'-'.join(sorted(want))}", lines, regs=regs, addresses=addrs)
    tr = at.translate(k, random.Random(1))
    assert not tr.ok
    assert {r.key for r in tr.reasons} == want, [str(r) for r in tr.reasons]
    rep = at.Exclusions()
    rep.add_translation(tr)
    text = rep.text()
    assert k.name in text and all(w in text for w in want), text


def test_tr_exclusion_edges():
    """Just outside each window, the kernel is translated: the windows
    have no margin."""
    for lines, addrs in (
            (["MAC GRF_B[1], GRF_A[0], SRF_M[0]", "NOP 1", "MOV ODD_BANK, GRF_B[2]", "EXIT"], None),
            # (NOP 1 here would make the MUL's write, at 2, meet the MOV's: write-merge)
            (["MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "NOP 2", "MOV GRF_A[5], SRF_M[1]", "EXIT"], None),
            (["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "NOP 1", "MOV GRF_A[0], SRF_M[1]", "EXIT"], None),
            (["MOV GRF_A[0], EVEN_BANK", "NOP 1", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], None),
            (["MOV EVEN_BANK, GRF_A[0]", "NOP 3", "MOV GRF_A[1], EVEN_BANK", "EXIT"],
             [(5, 3), (0, 0), (0, 0), (0, 0), (5, 3), (0, 0)])):
        tr = at.translate(kernel("edge", lines, addresses=addrs), random.Random(1))
        assert tr.ok, (lines, [str(r) for r in tr.reasons])


# The timing table against the probes' measurements (#147's notes on #118).
D23_L = {"MOV GRF_A[0], EVEN_BANK": 1, "ADD GRF_A[0], GRF_A[1], GRF_A[1]": 1,
         "ADD GRF_A[0], EVEN_BANK, GRF_A[1]": 2, "MUL GRF_A[0], GRF_A[1], SRF_M[2]": 1,
         "MUL GRF_A[0], EVEN_BANK, SRF_M[2]": 2, "MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]": 2,
         "MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_A[2]": 3}


def _gap(d):
    return [f"NOP {d - 1}"] if d > 1 else []


def test_tr_timing_probes():
    """Exclusions computed from the timing table, at the distances the
    probes measured: D22 (the reader 1 command after a register MAC, 2
    after a bank MAC), D23 (a producer of GRF_A[0], then MOV GRF_A[0],
    SRF_M[1] d commands later: affected for d = 1 to L, L the producer's
    write latency, up to 3, no margin), D15's and D26's pairs."""
    for mac, hit in (("MAC GRF_B[1], GRF_A[0], SRF_M[0]", {1}), ("MAC GRF_B[1], EVEN_BANK, SRF_M[0]", {2})):
        got = set()
        for d in (1, 2, 3):
            tr = at.translate(kernel("d22", [mac, *_gap(d), "MOV ODD_BANK, GRF_B[2]", "EXIT"]), random.Random(1))
            if not tr.ok:
                assert {r.key for r in tr.reasons} == {"grfb-port"}, (mac, d, tr.reasons)
                got.add(d)
        assert got == hit, (mac, got)
    for prod, L in D23_L.items():
        got = set()
        for d in (1, 2, 3, 4):
            tr = at.translate(kernel("d23", [prod, *_gap(d), "MOV GRF_A[0], SRF_M[1]", "EXIT"]), random.Random(1))
            if not tr.ok:
                assert {r.key for r in tr.reasons} <= {"write-order", "write-merge", "shared-port"}, tr.reasons
                got.add(d)
        assert got == set(range(1, L + 1)), (prod, L, got)
    for a, b in (("MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "MOV GRF_A[5], SRF_M[1]"),
                 ("MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]", "MOV GRF_A[5], SRF_M[1]"),
                 ("ADD GRF_A[0], GRF_A[1], EVEN_BANK", "MOV GRF_A[5], GRF_A[2]")):
        tr = at.translate(kernel("d26", [a, b, "EXIT"]), random.Random(1))
        assert {r.key for r in tr.reasons} == {"shared-port"}, (a, b, tr.reasons)


def _translated(rng, n, **kw):
    """n random kernels that translate, with addresses from a small pool."""
    out, tries = [], 0
    while len(out) < n:
        tries += 1
        assert tries < 50 * n, f"only {len(out)} of {tries} random kernels translate"
        k = tight_kernel(rng, f"r{tries}", **kw)
        tr = at.translate(k, rng)
        if not tr.ok:
            continue
        k2 = with_pool(k, tr, rng)
        tr2 = at.translate(k2, rng)
        out.append(tr2 if tr2.ok else tr)
    return out


def test_tr_never_silent(rng):
    """Every kernel given is translated or listed with a reason, and the
    report's counts add up; random kernels with random words among them."""
    rep = at.Exclusions()
    trs = []
    for i in range(150):
        if i % 3 == 0:
            k = at.Kernel(f"junk{i}", [rng.getrandbits(32) for _ in range(rng.randint(1, 6))] + [enc("EXIT")],
                          regs_all(rng))
        else:
            k = random_kernel(rng, f"k{i}")
        tr = at.translate(k, rng)
        assert tr.ok == (tr.words is not None) and all(r.key in at.REASONS for r in tr.reasons)
        rep.add_translation(tr)
        trs.append(tr)
    assert len(rep.kept) + len(rep.excluded) == 150
    assert set(rep.kept) == {t.name for t in trs if t.ok}
    text = rep.text()
    for t in trs:
        if not t.ok:
            assert f"  {t.name}:" in text
    for key, c in rep.counts().items():
        assert c == sum(1 for t in trs if key in {r.key for r in t.reasons})
    assert rep.kept and rep.excluded
    with pytest.raises(ValueError):
        rep.add_translation(trs[0])


def _pads(tr):
    return [pc for pc, o in enumerate(tr.orig) if o is None]


def _rules_ok(words, triggers):
    findings = [f for f in asm.check_rules(words)]
    legal = all(isa.legality(w, pc)[0] for pc, w in enumerate(words))
    return not findings and legal and not bank_rules(words, triggers)


def _model_rules(tr):
    """The rules the cycle-level model reports on the translated kernel's
    stream (#119): [TOP-HAZ-3], [TOP-HAZ-6], [TOP-ARCH-5], ..."""
    return sorted({r.rule for r in cp.run_model(tr, masks=False).reports})


def test_tr_nop_insertion(rng):
    """Translated kernels keep the assembler's rule checks ([TOP-HAZ-3],
    [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14]) and [TOP-HAZ-6] along their
    stream, and the cycle-level model, run on the stream, reports nothing
    (#119); every inserted NOP slot is needed: one slot fewer, in any of
    them, breaks [TOP-HAZ-3] or [TOP-HAZ-6], by those checks and by the
    model's report."""
    trs = _translated(rng, 60)
    padded = 0
    for tr in trs:
        trig = ast.bankside_stream(tr).triggers
        assert _rules_ok(tr.words, trig), (tr.name, [asm.disasm(w, p)[0] for p, w in enumerate(tr.words)])
        assert _model_rules(tr) == [], tr.name
        for i, p in enumerate(tr.pads):
            if not p:
                continue
            padded += 1
            fewer = list(tr.pads)
            fewer[i] -= 1
            words, orig = at._build(tr.base_words, fewer)
            t2 = at.Translation(tr.kernel, [], words=words, orig=orig, base_words=tr.base_words,
                                addresses=tr.addresses, anemos=tr.anemos, bank_init=tr.bank_init)
            t2.bankside, _ = at.run_steps(words, 0)
            t2.nop_addresses = [(0, 31)] * sum(orig[s.pc] is None for s in t2.bankside)
            assert not _rules_ok(words, ast.bankside_stream(t2).triggers), \
                f"{tr.name}: the NOP in front of word {i} works with {fewer[i]} slots"
            assert set(_model_rules(t2)) & {"TOP-HAZ-3", "TOP-HAZ-6"}, \
                f"{tr.name}: the model reports nothing with {fewer[i]} slots in front of word {i}"
    assert padded >= 10, f"only {padded} pads in 60 kernels: the test is too weak"


def test_tr_nop_cut_back():
    """A pad on a loop's back edge also lengthens the first pass, so a pad
    put in earlier becomes one slot too long and is cut back. Here word 2
    reads GRF_A[0] 2 slots after word 0 (first break: a slot in front of
    word 2); then word 1 reads GRF_A[1] 2 slots after word 3 across the back
    edge (a slot in front of word 1), which also puts word 0 and word 2 3
    slots apart: the slot in front of word 2 goes."""
    lines = ["MOV GRF_A[0], GRF_A[3]", "MOV GRF_A[2], GRF_A[1]", "MOV GRF_A[4], GRF_A[0]",
             "MOV GRF_A[1], GRF_A[5]", "JUMP -4, 1", "EXIT"]
    tr = at.translate(kernel("cut-back", lines), random.Random(1))
    assert tr.ok, [str(r) for r in tr.reasons]
    assert tr.pads == [0, 1, 0, 0, 0, 0]
    assert _rules_ok(tr.words, ast.bankside_stream(tr).triggers)


def test_tr_nop_insertion_bank():
    """[TOP-HAZ-6] across a loop's back edge: ANEMOS spends a command on the
    JUMP fetch, so the store and the next pass's read of its column are 4
    commands apart there and 3 slots apart in bankside; one NOP slot goes
    in front of the loop's first word, and the JUMP lands on it."""
    a = (0, 0)
    lines = ["MOV GRF_A[0], EVEN_BANK", "NOP 2", "MOV EVEN_BANK, GRF_A[1]", "NOP 2", "JUMP -4, 1", "EXIT"]
    k = kernel("haz6-loop", lines, addresses=[a] * 13)
    tr = at.translate(k, random.Random(1))
    assert tr.ok, [str(r) for r in tr.reasons]
    assert tr.pads == [1, 0, 0, 0, 0, 0]
    assert [asm.disasm(w, p)[0] for p, w in enumerate(tr.words)] == [
        "NOP 1", "MOV GRF_A[0], EVEN_BANK", "NOP 2", "MOV EVEN_BANK, GRF_A[1]", "NOP 2", "JUMP -5, 1", "EXIT"]
    assert _rules_ok(tr.words, ast.bankside_stream(tr).triggers)
    words, orig = at._build(tr.base_words, [0] * 6)
    t2 = at.Translation(k, [], words=words, orig=orig, base_words=tr.base_words, addresses=tr.addresses,
                        anemos=tr.anemos, bank_init=tr.bank_init, nop_addresses=[])
    t2.bankside, _ = at.run_steps(words, 0)
    assert bank_rules(words, ast.bankside_stream(t2).triggers) == [(6, 3)]


def test_tr_jump_recompute(rng):
    """Each JUMP still lands on the same kernel word (on the first NOP
    inserted in front of it, if any), keeps [TOP-ISA-14] and [TOP-ISA-7]."""
    trs = [t for t in _translated(rng, 60, loop=True)]
    moved = 0
    for tr in trs:
        for pc, w in enumerate(tr.words):
            d = isa.decode(w)
            if d.name != "JUMP":
                continue
            o = tr.orig[pc]
            t_new = pc - d.fields["imm0"]
            t_old = o - isa.decode(tr.base_words[o]).fields["imm0"]
            land = t_new if tr.orig[t_new] is not None else t_new + 1
            assert tr.orig[land] == t_old, (tr.name, pc)
            assert t_new == 0 or tr.orig[t_new - 1] is not None or tr.orig[t_new] is not None
            assert isa.legality(w, pc)[0]
            moved += d.fields["imm0"] != isa.decode(tr.base_words[o]).fields["imm0"]
        assert not [f for f in asm.check_rules(tr.words) if f.check in ("ISA-7", "ISA-6")]
    assert moved >= 10, f"only {moved} JUMPs recomputed: the test is too weak"


def test_tr_streams(rng):
    """bankside's stream: one trigger per slot, none for a JUMP, ANEMOS's
    address for each kernel instruction ([TOP-ARCH-6]); ANEMOS's: one
    command per cycle, one per JUMP fetch ([TOP-ISA-4]) and one per cycle
    of a NOP ([TOP-ISA-12]), WR exactly at stores, the bank column's lanes
    at loads, nothing in a host GRF write's 4 cycles (D17)."""
    for tr in _translated(rng, 40):
        bs, an = ast.bankside_stream(tr), ast.anemos_stream(tr)
        trace = []
        asm.check_rules(tr.words, trace=trace)
        slots = sum(isa.slots(tr.words[pc]) for _, pc, _, _ in trace if pc is not None)
        assert len(bs.triggers) == slots
        assert [t.pc for t in bs.triggers if isa.decode(tr.words[t.pc]).name == "JUMP"] == []
        # ANEMOS: one command per cycle, as the probes' control model runs it
        ctrl = ctrl_run(tr.kernel.words, len(an.pim))
        assert [c.cycle for c in an.pim] == list(range(an.pim[0].cycle, an.pim[0].cycle + len(an.pim)))
        assert [c.step.pc if c.step.kind != "wait" else (c.step.pc + 1) % 32 for c in an.pim] == [p for p, _, _ in ctrl]
        assert sum(c.step.kind == "jump" for c in an.pim) == sum(e and w >> 28 == 1 for _, w, e in ctrl)
        assert isa.decode(tr.kernel.words[ctrl[-1][0]]).name == "EXIT"
        # addresses: kernel slots, in order, the same on both sides
        a_addr = [(c.row, c.col) for c in an.pim if c.step.kind != "jump"]
        b_addr = [(t.row, t.col) for t in bs.triggers if t.orig is not None]
        assert a_addr == b_addr == tr.addresses
        for c in an.pim:
            d = isa.decode(tr.base_words[c.step.pc])
            exec_ = c.step.kind == "exec"
            stores = exec_ and d.name == "MOV" and isa.is_bank(d.ops["dst"])
            assert c.store == stores
            loads = exec_ and d.name in ("MOV", "ADD", "MUL", "MAD", "MAC") and \
                any(isa.is_bank(d.ops[f]) for f in ("src0", "src1") if f in d.ops)
            assert (c.load is not None) == loads
            if loads:
                assert c.load == tr.bank_init[(c.bank, c.row, c.col)]
        for h, nxt in zip(an.host, an.host[1:] + [None]):
            nc = nxt.cycle if nxt else an.pim[0].cycle
            assert nc - h.cycle >= (4 if h.file.startswith("GRF") else 1)
        assert [h.file for h in bs.cfg if h.file == "CRF"] == ["CRF"] * len(tr.words)
        assert [h.data for h in bs.cfg if h.file == "CRF"] == tr.words


def _inorder_original(tr):
    """Model(inorder=True) on the kernel's own words translated without
    NOPs (tr.base_words, the JUMPs' IMM0 as written), one trigger per slot
    at the kernel's addresses (tr.addresses, which are those slots in
    order), the same loads and bank."""
    h = Harness(Model(inorder=True))
    s = ast.bankside_stream(tr)
    for w in s.cfg:
        if w.file != "CRF":
            h.load(w.file, w.idx, ast.lanes_to_int(w.data) if isinstance(w.data, list) else w.data)
    h.program(tr.base_words)
    for (b, row, col), lanes in s.bank_init.items():
        h.bank.preload(b, row, col, ast.lanes_to_int(lanes))
    steps, _ = at.run_steps(tr.base_words, 0)
    assert len(steps) == len(tr.addresses)
    h.run(tr.addresses)
    return h


def _state(h):
    regs = {(f, i): h.read(f, i) for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A") for i in range(8)}
    return [(w.sel, w.row, w.col, w.data) for w in h.bank_writes()], regs


def test_tr_preserves_meaning(rng):
    """The translated kernel runs the same kernel instructions in the same
    order as ANEMOS does (bankside's run by the assembler's walker, ANEMOS's
    by the probes' control model), each translated word as translate_word
    gives it (JUMP's IMM0 aside), with the same addresses: so the bank
    writes can differ only by the intended differences and by timing, which
    the exclusions and the inserted NOPs remove. And on the model (#119):
    the cycle-level model on the translated kernel and its stream gives the
    same bank writes, in order, and the same register contents as
    Model(inorder=True), where every slot sees every earlier result, on the
    kernel's own words in the original order."""
    for tr in _translated(rng, 60):
        assert _state(cp.run_model(tr, masks=False)) == _state(_inorder_original(tr)), tr.name
        trace = []
        asm.check_rules(tr.words, trace=trace)
        b_seq = [tr.orig[pc] for _, pc, _, _ in trace if pc is not None and tr.orig[pc] is not None]
        ctrl = ctrl_run(tr.kernel.words, len(tr.anemos))
        a_seq = [p for p, w, e in ctrl if e and w >> 28 != 1]
        assert b_seq == a_seq, tr.name
        for pc, w in enumerate(tr.words):
            o = tr.orig[pc]
            if o is None:
                assert isa.decode(w).name == "NOP"
            elif isa.decode(w).name != "JUMP":
                assert w == at.translate_word(tr.kernel.words[o])[0]


def test_tr_report_counts():
    """The report: every reason counted once per kernel, kernels named."""
    rep = at.Exclusions()
    for i, (want, lines, regs, addrs) in enumerate(EXCLUDED):
        rep.add_translation(at.translate(kernel(f"e{i}", lines, regs=regs, addresses=addrs), random.Random(1)))
    rep.add_translation(at.translate(kernel("ok", ["MOV GRF_A[1], GRF_A[0]", "EXIT"]), random.Random(1)))
    rep.add("ok", at.Reason("nan-timeout", detail="model: NaN into MUL"))
    c = rep.counts()
    assert c["nan-timeout"] == 1 and c["illegal"] == 2 and c["too-long"] == 2
    assert len(rep.excluded) == len(EXCLUDED) + 1 and rep.kept == []
    assert "nan-timeout" in rep.text()
