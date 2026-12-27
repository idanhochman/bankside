"""The model's control flow and decode: NOP, JUMP, EXIT, the PC, illegal
words and ignored fields. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_control.py and
test_model_flags.py". The expected slot sequences are written here from
the programmer's guide's rules, or read from its worked tables
(model_spec_cases.py). Results are observed on the ports (debug reads, bank
columns, err_illegal) and, for the loop state the ports don't show, on the
model's slot trace (CycleOut.slot). A MAC that adds 1.0 x 1.0 into a GRF_B
entry counts how many times its slot ran.
"""
import random

import numpy as np
import pytest

import asm
import isa
import model_spec_cases as msc
import spec_cases
from model_util import Bench, nprng, pack, unpack, rand_fp16, rand_scalar, FILE_SEL

ONE = 0x3C00
COUNTER = "MAC GRF_B[{i}], GRF_A[0], SRF_M[0]"      # GRF_B[i] += 1.0 x 1.0


def counted(i):
    return COUNTER.format(i=i)


def count_bench(text, allow=(), words=None, counters=8):
    """A bench whose GRF_B[0..counters-1] start at 0.0, GRF_A[0] and SRF_M[0]
    at 1.0, so each counter MAC adds 1."""
    b = Bench(text, allow=allow, words=words)
    b.load("GRF_A", 0, pack([ONE] * 16))
    b.load("SRF_M", 0, ONE)
    for i in range(counters):
        b.load("GRF_B", i, 0)
    return b


def count(b, i):
    """GRF_B[i] as the number of MACs that ran into it (exact up to 2048)."""
    lanes = unpack(b.read("GRF_B", i))
    assert (lanes == lanes[0]).all()
    return int(np.array([lanes[0]], dtype=np.uint16).view(np.float16)[0])


def kinds(b):
    return [(s.kind, s.pc) for s in b.h.slots()]


def triggers(n):
    return [(0, 0)] * n


# ------------------------------------------------------------------ NOP


@pytest.mark.parametrize("n", [0, 1, 2, 255])
def test_control_nop(n):
    """[TOP-ISA-12], [TOP-PIPE-3]: `NOP n` takes max(n, 1) slots, one per
    trigger; the next instruction issues on the trigger after its last
    slot. Observed on the slots and on the MAC's result, which isn't there
    until that trigger has come."""
    slots = max(n, 1)
    b = count_bench(f"NOP {n}\n{counted(1)}\nEXIT\n")
    b.run(triggers(slots), drain=False)
    assert count(b, 1) == 0
    b.run(triggers(2))
    assert count(b, 1) == 1
    want = [("NOP", 0)] + [("NOPSLOT", 0)] * (slots - 1) + [("OP", 1), ("EXIT", 2)]
    assert kinds(b) == want
    assert b.reports == []


# ------------------------------------------------------------------ JUMP


def test_control_jump_table():
    """[TOP-ISA-3]: each row of the loop-state table, [TOP-ISA-13] and
    [TOP-ISA-4]. The body runs IMM1 + 1 times; the JUMP takes no slot.
    Then the guide's `JUMP -1, 2` trace, read from its text."""
    # Rows 1, 3 and 4 with IMM1 = 2, then row 2 (IMM1 = 0), then a later
    # JUMP starts a loop of its own.
    b = count_bench(f"{counted(0)}\nJUMP -1, 2\n{counted(1)}\nJUMP -1, 0\n{counted(2)}\n"
                    "JUMP -1, 1\nEXIT\n")
    # slots: 3 x PC0, PC2 (JUMP at 1 falls through), PC4 (JUMP at 3 never
    # taken), PC4 again, EXIT
    b.run(triggers(7))
    assert (count(b, 0), count(b, 1), count(b, 2)) == (3, 1, 2)
    s = b.h.slots()
    want = [  # (kind, pc, jump resolved, active after, cnt after (None: don't care))
        ("OP", 0, None, 0, None),
        ("OP", 0, 1, 1, 1),       # row 1: active 0, IMM1 = 2 >= 1: jump, cnt = IMM1 - 1
        ("OP", 0, 1, 1, 0),       # row 3: active 1, cnt 1 != 0: jump, cnt - 1
        ("OP", 2, 1, 0, None),    # row 4: active 1, cnt 0: fall through, active 0
        ("OP", 4, 3, 0, None),    # row 2: active 0, IMM1 = 0: never taken
        ("OP", 4, 5, 1, 0),       # row 1 again for the JUMP at PC 5
        ("EXIT", 6, 5, 0, None),  # row 4
    ]
    got = [(x.kind, x.pc, x.jump_pc, x.loop_active, x.loop_cnt if w[4] is not None else None)
           for x, w in zip(s, want)]
    assert got == want
    assert b.reports == []

    # IMM1 = 1, 2047; IMM0 = 1 and IMM0 = PC.
    for imm1 in (1, 7, 2047):
        for body in (1, 3):                           # IMM0 = 1; IMM0 = PC = 3
            pre = "" if body == 3 else "NOP 1\nNOP 1\n"
            lines = pre + "\n".join([counted(0)] + ["NOP 1"] * (body - 1))
            b = count_bench(lines + f"\nJUMP -{body}, {imm1}\nEXIT\n")
            n_slots = (3 - body) + body * (imm1 + 1) + 1
            b.run(triggers(n_slots))
            assert count(b, 0) == imm1 + 1, (imm1, body)
            assert b.h.slots()[-1].kind == "EXIT"
            assert all(x.kind != "JUMP" for x in b.h.slots())
            assert b.reports == []

    jump_guide_trace()


def jump_guide_trace():
    """The guide's `JUMP -1, 2` worked case, row by row from its table:
    the JUMP fetched, the loop state after, the instruction issued and the
    PC after."""
    prog, rows = msc.loop_trace()
    b = Bench(prog)
    for c in range(32):
        b.bank("EVEN_BANK", 0, c, pack([c] * 16))
    b.run([(0, k) for k in range(len(rows))])
    s = b.h.slots()
    assert len(s) == len(rows)
    for x, (slot, jpc, act, cnt, taken, kind, pc, pc_after) in zip(s, rows):
        assert (x.kind, x.pc, x.pc_after, x.jump_pc) == (kind, pc, pc_after, jpc), slot
        if jpc is not None:
            assert x.loop_active == act, slot
            if act:
                assert x.loop_cnt == cnt, slot
    assert b.reports == []


@pytest.mark.parametrize("case", [6, 7, 8, 9])
def test_control_jump_broken(case):
    """[TOP-ISA-26], [TOP-ISA-27], [TOP-ISA-28], with [TOP-ISA-6] and
    [TOP-ISA-7] broken: the guide's cases 6 to 9, slot by slot against the
    bankside columns of its tables (issued, err_illegal after the slot,
    loop state after). Case 8 never reaches EXIT: run for its 14 slots,
    then reset."""
    prog = spec_cases.jump_cases()[case]
    rows = msc.jump_case_tables()[case]
    b = Bench(prog, allow=asm.WAIVABLE)
    for c in range(32):
        b.bank("EVEN_BANK", 0, c, pack([c] * 16))
        b.bank("ODD_BANK", 0, c, pack([c + 100] * 16))
    outs = b.run([(0, k) for k in range(len(rows))], drain=False)
    outs.append(b.h.step())                            # err_illegal after the last slot
    s = b.h.slots()
    for k, (slot, kind, pc, err, act, cnt) in enumerate(rows):
        x = s[k]
        got_pc = x.hold_pc if kind == "HOLD" else x.pc
        assert (x.kind, got_pc) == (kind, pc), f"case {case} slot {slot}"
        assert outs[k + 1].err_illegal == err, f"case {case} slot {slot}: err_illegal"
        assert x.loop_active == act, f"case {case} slot {slot}: loop_active"
        if cnt is not None:
            assert x.loop_cnt == cnt, f"case {case} slot {slot}: loop_cnt"
    if case == 8:
        assert b.h.step().busy == 1                    # still in the loop
        b.h.reset()
        assert b.h.step().busy == 0                    # [TOP-IF-4], [TOP-IF-7]
    # The run-time rule reports (#115), as the guide's "JUMP rules: the
    # text and the run" defines them: [TOP-ISA-14] in the slot of the
    # illegal JUMP; [TOP-ISA-7] in each NOP 1 slot; [TOP-ISA-6] where a
    # JUMP is resolved with loop_active = 1 that the other JUMP set. Case 8:
    # the JUMP at PC 4 sets the loop in slots 5, 8, 11 and 14, and the JUMP
    # at PC 2 resolves under it in slots 7, 10 and 13.
    want = {6: [("TOP-ISA-14", 2)], 7: [("TOP-ISA-14", 3)],
            8: [("TOP-ISA-6", 7), ("TOP-ISA-6", 10), ("TOP-ISA-6", 13)],
            9: [("TOP-ISA-7", 3)]}[case]
    slot_of = {x.cycle: k + 1 for k, x in enumerate(s)}
    assert [(r.rule, slot_of[r.cycle]) for r in b.reports] == want


def test_control_exit():
    """[TOP-ISA-5]: EXIT takes one slot, PC <- 0 and the loop state clear;
    the next trigger starts again at CRF[0]. After a loop that ends into
    EXIT (and after a JUMP with IMM1 = 0 that falls through into EXIT), the
    next run's JUMP starts its loop afresh: the body runs IMM1 + 1 times
    again."""
    b = count_bench(f"{counted(0)}\nJUMP -1, 2\nEXIT\n")
    for run in range(1, 4):
        b.run(triggers(4))
        assert count(b, 0) == 3 * run
        assert b.h.slots()[-1].kind == "EXIT" and b.h.slots()[-1].pc_after == 0
        assert b.h.slots()[-4].pc == 0
    b = count_bench(f"{counted(0)}\nJUMP -1, 0\nEXIT\n")
    b.run(triggers(2))
    b.run(triggers(2))
    assert count(b, 0) == 2
    assert [k for k, _ in kinds(b)] == ["OP", "EXIT", "OP", "EXIT"]
    assert b.reports == []


def test_pc_wrap():
    """[TOP-ISA-8]: a 32-word program with no EXIT goes from PC 31 to 0.
    Also through the other instructions that end at PC 31: a JUMP falling
    through (pcu_ctrl [CTRL-7]: PC + 1 modulo 32), `NOP 2` and an
    illegal word."""
    body = ["NOP 1"] * 32
    body[0] = counted(0)
    b = count_bench("\n".join(body) + "\n")
    b.run(triggers(33), drain=False)
    assert [x.pc for x in b.h.slots()] == list(range(32)) + [0]
    assert b.h.slots()[31].pc_after == 0
    b.run(triggers(1))
    assert count(b, 0) == 2

    for last, n_slots, want_kinds in [
        ("JUMP -1, 1", 31 + 1 + 1, ["OP", "OP"]),     # PC 30 twice, then PC 0
        ("NOP 2", 31 + 2 + 1, ["NOP", "NOPSLOT", "OP"]),
        (".word 0x30000000", 31 + 1 + 1, ["ILL", "OP"]),  # reserved opcode 3
    ]:
        words = ["NOP 1"] * 32
        words[0] = counted(0)
        words[30] = counted(1)
        words[31] = last
        b = count_bench("\n".join(words) + "\n", allow=("illegal",))
        b.run(triggers(n_slots), drain=False)
        tail = b.h.slots()[-len(want_kinds):]
        assert [x.kind for x in tail] == want_kinds, last
        assert tail[-1].pc == 0, last
        b.run(triggers(1))
        assert count(b, 0) == 2, last


# ------------------------------------------------------------------ illegal words


def illegal_words(rng):
    """(class, word, pc) for each class of [VER-8]; pc None: any PC."""
    enc = asm.encode
    out = []
    for op in isa.RESERVED_OPCODES:                                # reserved opcode
        out.append(("reserved opcode", (op << 28) | rng.getrandbits(28), None))
    for name, fld in [("MOV", "src0"), ("MOV", "dst"), ("ADD", "src1"), ("MUL", "dst"),
                      ("MAD", "src0"), ("MAC", "src1"), ("FILL", "src0")]:
        for code in isa.RESERVED_OPERAND_CODES:                    # reserved operand code
            f = {"dst": "GRF_A" if name != "MAC" else "GRF_B", "src0": "GRF_B", "src1": "GRF_A"}
            if name in ("MOV", "FILL"):
                f.pop("src1")
            if name == "MAD":
                f["src2"] = "SRF_A"
            f[fld] = code
            out.append(("reserved operand code", enc(name, **f), None))
    for text in ["MOV GRF_B[0], EVEN_BANK", "MOV EVEN_BANK, GRF_B[1]", "MOV EVEN_BANK, ODD_BANK",
                 "MOV SRF_M[0], EVEN_BANK", "FILL GRF_A[0], GRF_B[1]", "ADD GRF_A[0], EVEN_BANK, ODD_BANK",
                 "ADD GRF_A[0], SRF_A[1], SRF_A[2]", "ADD GRF_A[0], GRF_A[1], SRF_M[0]",
                 "ADD SRF_A[0], GRF_A[1], GRF_A[2]", "MUL GRF_A[0], SRF_M[1], GRF_A[0]",
                 "MAC GRF_A[0], GRF_A[1], EVEN_BANK", "MAD GRF_A[0], SRF_A[1], GRF_A[1], SRF_A[1]"]:
        out.append(("combination", asm.assemble(text, allow=("illegal",)).words[0], None))
    for name in ("ADD", "MUL", "MAD", "MAC"):                      # A = 1
        f = {"dst": "GRF_B", "src0": "GRF_A", "src1": "GRF_A", "aam": 1}
        if name == "MAD":
            f["src2"] = "SRF_A"
        out.append(("A = 1", enc(name, **f), None))
    for code in range(8):                                          # MAD SRC2 != SRF_A
        if code != isa.OPERANDS["SRF_A"]:
            out.append(("MAD SRC2", enc("MAD", dst="GRF_A", src0="GRF_B", src1="GRF_A", src2=code), None))
    for pc in (1, 5, 17, 29):                                      # JUMP IMM0 out of range
        for imm0 in (0, pc + 1, 255):
            out.append(("JUMP range", enc("JUMP", imm0=imm0, imm1=rng.randrange(2048)), pc))
    for imm0 in (0, 1, 7):                                         # every JUMP at PC 0
        out.append(("JUMP at PC 0", enc("JUMP", imm0=imm0, imm1=3), 0))
    return out


def test_illegal_classes(rng):
    """[TOP-ISA-2], [TOP-ISA-23], [TOP-ISA-24], [TOP-ISA-26]: each illegal
    class takes one slot, writes nothing (every register-file entry and
    bank column checked), reads no bank, leaves the loop state and NOP
    counter alone, sets PC + 1, and sets err_illegal from the next cycle,
    sticky through EXIT and a new run. Then inside a loop body, an
    out-of-range JUMP held over from another JUMP, and the guide's
    [TOP-ISA-2] worked program."""
    g = nprng(rng)
    for cls, w, at in illegal_words(rng):
        assert not isa.legality(w, at if at is not None else 31)[0], (cls, hex(w))
        pc = at if at is not None else rng.randrange(0, 4)
        words = asm.assemble("\n".join([counted(0)] * pc), allow=()).words if pc else []
        words = words + [w] + asm.assemble(f"{counted(1)}\nEXIT\n").words
        b = count_bench(None, words=words, counters=2)
        regs = {}
        for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A"):
            for i in range(8):
                if (f, i) in (("GRF_A", 0), ("SRF_M", 0), ("GRF_B", 0), ("GRF_B", 1)):
                    continue
                regs[(f, i)] = rand_scalar(g) if f.startswith("SRF") else pack(rand_fp16(g))
                b.load(f, i, regs[(f, i)])
        cols = {(s, c): pack(rand_fp16(g)) for s in (0, 1) for c in range(4)}
        for (s, c), v in cols.items():
            b.h.bank.preload(s, 0, c, v)
        n = pc + 3
        outs = b.run([(0, k % 4) for k in range(n)], drain=False)
        b.h.drain()
        s = b.h.slots()
        want = [("OP", k) for k in range(pc)] + [("ILLJ" if cls.startswith("JUMP") else "ILL", pc),
                                                ("OP", pc + 1), ("EXIT", pc + 2)]
        assert [(x.kind, x.pc) for x in s] == want, (cls, hex(w))
        ill = outs[pc]
        assert ill.bank_rd is None and ill.err_illegal == 0, (cls, hex(w))
        assert outs[pc + 1].err_illegal == 1
        assert s[pc].pc_after == pc + 1 and s[pc].nop_cnt == 0 and s[pc].loop_active == 0
        assert (count(b, 0), count(b, 1)) == (pc, 1)
        for (f, i), v in regs.items():
            assert b.read(f, i) == v, (cls, hex(w), f, i)
        assert b.h.bank.cols == {(s_, 0, c): v for (s_, c), v in cols.items()}
        assert b.h.bank_writes() == []
        # sticky through EXIT and a new run
        b.run(triggers(n))
        assert b.err_illegal() == 1
        # an out-of-range JUMP also breaks [TOP-ISA-14], once per run (#115)
        want = ["TOP-ISA-14"] * 2 if cls.startswith("JUMP") else []
        assert [r.rule for r in b.reports] == want, (cls, hex(w))
    illegal_in_loop()
    isa2_worked_case()


def illegal_in_loop():
    """[TOP-ISA-24] inside a loop body: the illegal word leaves the loop
    state alone, so the body still runs IMM1 + 1 times; also an
    out-of-range JUMP held over from another JUMP ([TOP-ISA-27]): first
    the NOP 1 slot (err_illegal still 0), then the illegal JUMP."""
    for w in (0x30000000, asm.encode("JUMP", imm0=0, imm1=5), asm.encode("JUMP", imm0=9, imm1=1)):
        words = (asm.assemble(counted(0)).words + [w, asm.encode("JUMP", imm0=2, imm1=2)]
                 + asm.assemble("EXIT").words)
        b = count_bench(None, words=words)
        outs = b.run(triggers(7))
        assert count(b, 0) == 3
        assert [k for k, _ in kinds(b)][:2] == ["OP", "ILL" if w == 0x30000000 else "ILLJ"]
        assert [x.loop_active for x in b.h.slots()] == [0, 0, 1, 1, 1, 1, 0]
        assert outs[1].err_illegal == 0 and outs[2].err_illegal == 1

    words = asm.assemble(f"{counted(0)}\nJUMP -1, 0").words + [asm.encode("JUMP", imm0=3, imm1=1)]
    words += asm.assemble(f"{counted(1)}\nEXIT").words
    b = count_bench(None, words=words)
    outs = b.run(triggers(4))
    outs.append(b.h.step())
    s = b.h.slots()
    assert [x.kind for x in s] == ["OP", "HOLD", "ILLJ", "OP"]
    assert s[1].hold_pc == 2 and s[2].pc == 2 and s[3].pc == 3
    assert [o.err_illegal for o in outs] == [0, 0, 0, 1, 1]
    b.run(triggers(1))
    assert (count(b, 0), count(b, 1)) == (1, 1)


def isa2_worked_case():
    """The guide's [TOP-ISA-2] worked program: the slots of its bankside
    column (PC 0 to 4), err_illegal from slot 2 on, GRF_B[0] unchanged, no
    bank read in the illegal slot, the store in slot 4."""
    rows = msc.isa2_table()
    b = Bench(spec_cases.isa2_case(), allow=("illegal",))
    b.load("GRF_B", 0, 0x1234)
    b.bank("EVEN_BANK", 0, 0, pack(range(16)))
    b.bank("EVEN_BANK", 0, 1, pack([9] * 16))
    outs = b.run([(0, 0), (0, 1), (0, 2), (0, 3), (0, 4)])
    assert [x.pc for x in b.h.slots()] == [int(t.split(":")[0][3:]) for _, t in rows]
    assert outs[1].bank_rd is None and outs[2].err_illegal == 1 and outs[4].err_illegal == 1
    assert b.read("GRF_B", 0) == 0x1234
    assert b.column("EVEN_BANK", 0, 3) == pack(range(16))


# ------------------------------------------------------------------ ignored fields


def random_legal(rng):
    name = rng.choice(["MOV", "FILL", "ADD", "MUL", "MAD", "MAC"])
    combo = rng.choice(isa.legal_combinations(name))
    ops = []
    for fld in ("dst", "src0", "src1"):
        if fld in combo:
            n = combo[fld]
            ops.append(n if isa.is_bank(n) else f"{n}[{rng.randrange(8)}]")
    if name == "MAD":
        j = rng.randrange(8) if isa.is_bank(combo["src1"]) else int(ops[2].split("[")[1][0])
        ops.append(f"SRF_A[{j}]")
    relu = name == "MOV" and rng.random() < 0.5
    return f"{name}{'(RELU)' if relu else ''} " + ", ".join(ops)


def dirty(word, rng):
    """`word` with random values in every field it ignores and every unused
    bit ([TOP-ISA-1], [TOP-ISA-9], [TOP-ISA-10], [TOP-ISA-16], [TOP-ISA-25])."""
    d = isa.decode(word)
    for f in isa.ignored_fields(d):
        msb, lsb = isa.FORMATS[d.format][f]
        word = isa.put(word, d.format, f, rng.getrandbits(msb - lsb + 1))
    return word | (rng.getrandbits(32) & isa.unused_mask(d.format))


def test_ignored_fields(rng):
    """Random legal instructions, and NOP and EXIT, with random values in
    every ignored field give the results of the assembled word, and
    err_illegal stays 0."""
    g = nprng(rng)
    for _ in range(150):
        text = random_legal(rng)
        clean = asm.assemble(text).words[0]
        noisy = dirty(clean, rng)
        nop = asm.assemble("NOP 2").words[0]
        exit_ = asm.assemble("EXIT").words[0]
        seed = rng.getrandbits(32)
        results = []
        for words in ([nop, clean, exit_], [dirty(nop, rng), noisy, dirty(exit_, rng)]):
            r = random.Random(seed)
            gg = np.random.default_rng(seed)
            b = Bench(words=words)
            for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A"):
                for i in range(8):
                    b.load(f, i, rand_scalar(gg) if f.startswith("SRF") else pack(rand_fp16(gg)))
            for s in (0, 1):
                b.h.bank.preload(s, 2, 9, pack(rand_fp16(gg)))
            b.run([(2, 9)] * 4)
            assert b.err_illegal() == 0, (text, hex(noisy))
            regs = [b.read(f, i) for f in ("GRF_A", "GRF_B", "SRF_M", "SRF_A") for i in range(8)]
            results.append((regs, b.h.bank.cols, [x.kind for x in b.h.slots()]))
            assert b.reports == []
        assert results[0] == results[1], (text, hex(clean), hex(noisy))
        assert results[0][2] == ["NOP", "NOPSLOT", "OP", "EXIT"]
