"""The assembler's programming-rule checks. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_asm_rules.py: the programming
rules". The rules: [TOP-HAZ-3] and [TOP-HAZ-4] (theory_of_operation.md,
hazards), [TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14] (programmer's guide,
programming rules). Programs are written here from those rules; the guide's
own programs are read from its text.
"""
import pytest

import asm
import spec_cases


def found(src, allow=()):
    """The (check, pc) of every finding of `src`, with everything waived."""
    prog = asm.assemble(src, allow=set(asm.WAIVABLE))
    return sorted((f.check, f.pc) for f in prog.findings)


def gap(k):
    """Text putting the consumer k slots after the producer: NOP k-1 between
    (none for k = 1)."""
    return "" if k == 1 else f"NOP {k - 1}\n"


# Producers of GRF_B[3] (the MAC can only write GRF_B), and of SRF_A[3] / SRF_M[3].
GRF_PRODUCERS = [
    "MOV GRF_B[3], GRF_A[0]",          # vector copy
    "MOV GRF_B[3], SRF_M[0]",          # SRF broadcast
    "MOV GRF_B[3], ODD_BANK",          # bank load
    "MOV(RELU) GRF_B[3], ODD_BANK",
    "FILL GRF_B[3], ODD_BANK",         # FILL load
    "ADD GRF_B[3], GRF_A[0], GRF_A[1]",
    "MUL GRF_B[3], GRF_A[0], SRF_M[1]",
    "MAD GRF_B[3], GRF_A[0], EVEN_BANK, SRF_A[1]",
    "MAC GRF_B[3], GRF_A[0], EVEN_BANK",
]
GRF_CONSUMERS = [                       # each reads GRF_B[3] in one place
    "ADD GRF_A[5], GRF_B[3], GRF_A[1]",            # src0
    "MUL GRF_A[5], GRF_A[1], GRF_B[3]",            # src1
    "MAD GRF_A[5], EVEN_BANK, GRF_B[3], SRF_A[3]",  # MAD src1
    "MAC GRF_B[6], GRF_B[3], EVEN_BANK",           # MAC src0
    "MOV ODD_BANK, GRF_B[3]",                      # a store's source
    "FILL ODD_BANK, GRF_B[3]",
    "MOV SRF_M[0], GRF_B[3]",                      # GRF -> SRF
]
SRF_PRODUCERS = [
    "MOV SRF_A[3], GRF_A[0]",
    "MOV SRF_A[3], SRF_M[0]",
    "MOV(RELU) SRF_A[3], GRF_B[0]",
]
SRF_CONSUMERS = [
    "MAD GRF_A[5], GRF_A[1], EVEN_BANK, SRF_A[3]",  # the MAD addend, bank src1
    "MAD GRF_A[5], GRF_A[1], SRF_M[3], SRF_A[3]",   # the MAD addend, SRF_M src1
    "ADD GRF_A[5], GRF_A[1], SRF_A[3]",             # ADD src1
    "ADD GRF_A[5], SRF_A[3], EVEN_BANK",            # ADD src0
    "MOV GRF_A[5], SRF_A[3]",                       # MOV src0
]
SRFM_PAIRS = [("MOV SRF_M[3], GRF_A[0]", "MUL GRF_A[5], EVEN_BANK, SRF_M[3]"),
              ("MOV SRF_M[3], SRF_A[0]", "MAC GRF_B[6], GRF_A[1], SRF_M[3]")]


def pairs():
    out = [(p, c) for p in GRF_PRODUCERS for c in GRF_CONSUMERS]
    out += [(p, c) for p in SRF_PRODUCERS for c in SRF_CONSUMERS]
    return out + SRFM_PAIRS


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_rule_haz3_distance(k):
    """[TOP-HAZ-3]: consumer k slots after its producer: rejected below 3,
    accepted from 3; a consumer of another entry is never rejected."""
    n = 0
    for p, c in pairs():
        src = f"{p}\n{gap(k)}{c}\nEXIT\n"
        cpc = 1 if k == 1 else 2
        if k < 3:
            with pytest.raises(asm.AsmError) as e:
                asm.assemble(src)
            got = [(f.check, f.rule, f.pc) for f in e.value.findings]
            assert got == [("HAZ-3", "TOP-HAZ-3", cpc)], (p, c, k)
        else:
            assert asm.assemble(src).findings == [], (p, c, k)
        # the same consumer reading another entry
        other = c.replace("[3]", "[4]")
        assert asm.assemble(f"{p}\n{gap(k)}{other}\nEXIT\n").findings == [], (p, other)
        n += 1
    assert n == len(GRF_PRODUCERS) * len(GRF_CONSUMERS) + 15 + 2


def test_rule_haz4_exempt():
    """[TOP-HAZ-4]: a MAC right after any producer of its GRF_B entry is
    accepted; a MAC that reads that entry as src0 or src1 is not."""
    for p in GRF_PRODUCERS:
        assert asm.assemble(f"{p}\nMAC GRF_B[3], GRF_A[0], EVEN_BANK\nEXIT\n").findings == [], p
        for c in ("MAC GRF_B[3], GRF_B[3], EVEN_BANK", "MAC GRF_B[5], ODD_BANK, GRF_B[3]"):
            assert found(f"{p}\n{c}\nEXIT\n") == [("HAZ-3", 1)], (p, c)
    # back-to-back MACs into one entry, as in the guide's GEMV
    assert asm.assemble("MAC GRF_B[0], EVEN_BANK, SRF_M[0]\n" * 8 + "EXIT\n").findings == []


def test_rule_haz3_paths():
    """[TOP-HAZ-3] along the run: the loop's back edge, the fall-through
    (a JUMP takes no slot, [TOP-ISA-4]), IMM1 = 0 (no back edge,
    [TOP-ISA-13]), NOP 0 as one slot ([TOP-ISA-12]), the PC wrap 31 -> 0."""
    body = ("ADD GRF_B[0], GRF_A[1], GRF_A[1]\n"    # PC 0: reads GRF_A[1]
            "NOP 2\n"                               # PC 1
            "MOV GRF_A[1], EVEN_BANK\n")            # PC 2: writes GRF_A[1]
    # back edge: PC 0 is the next slot after PC 2
    assert found(body + "JUMP -3, 1\nEXIT\n") == [("HAZ-3", 0)]
    assert found(body + "NOP 1\nJUMP -4, 1\nEXIT\n") == [("HAZ-3", 0)]     # k = 2
    assert found(body + "NOP 2\nJUMP -4, 1\nEXIT\n") == []                 # k = 3
    # IMM1 = 0: never taken, no back edge
    assert found(body + "JUMP -3, 0\nEXIT\n") == []
    # fall-through: the JUMP takes no slot
    assert found(body + "JUMP -3, 1\nADD GRF_B[1], GRF_A[1], GRF_A[0]\nEXIT\n") == [("HAZ-3", 0), ("HAZ-3", 4)]
    assert found(body + "JUMP -3, 2\nNOP 2\nMOV EVEN_BANK, GRF_A[1]\nEXIT\n") == [("HAZ-3", 0)]
    # NOP 0 is one slot, not none and not 256
    p, c = "MOV GRF_A[1], EVEN_BANK\n", "ADD GRF_B[0], GRF_A[1], GRF_A[0]\n"
    assert found(p + "NOP 0\n" + c + "EXIT\n") == [("HAZ-3", 2)]
    assert found(p + "NOP 0\nNOP 0\n" + c + "EXIT\n") == []
    assert found(p + "NOP 255\n" + c + "EXIT\n") == []
    # the wrap: 32 words, no EXIT; PC 31 writes what PC 0 reads
    fill = "NOP 1\n"
    wrap = c + fill * 30 + p                     # PC 0 consumer, PC 31 producer
    assert found(wrap) == [("HAZ-3", 0)]
    wrap_ok = c + fill * 28 + p + fill * 2       # producer at PC 29: k = 3 across the wrap
    assert found(wrap_ok) == []
    # a short program that runs off its end doesn't wrap
    assert found(c + fill * 2 + p) == []


def test_rule_jumps():
    """[TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14]: each rejected with its rule."""
    m = "MOV GRF_A[0], EVEN_BANK\n"
    cases = [
        # nested: the inner JUMP at PC 2 is inside the outer loop's body (PC 0 to 3)
        (m + m + "JUMP -1, 1\n" + m + "JUMP -4, 1\nEXIT\n", [("ISA-6", 2)]),
        # loops in sequence are fine
        (m + "JUMP -1, 1\n" + m + "JUMP -1, 1\nEXIT\n", []),
        # an IMM1 = 0 JUMP starts no loop, so it has no body to be inside
        (m + m + "JUMP -1, 1\n" + m + "JUMP -4, 0\nEXIT\n", []),
        # a JUMP right after a JUMP
        (m + "JUMP -1, 1\nJUMP -2, 0\nEXIT\n", [("ISA-7", 2)]),
        # a JUMP at a JUMP's target (also inside its body: [TOP-ISA-6])
        (m + "JUMP -1, 1\n" + m + "JUMP -2, 1\nEXIT\n", [("ISA-6", 1), ("ISA-7", 3)]),
        # IMM0 out of range: 0, above the PC
        (m + "JUMP -0, 1\nEXIT\n", [("ISA-14", 1)]),
        (m + "JUMP -2, 1\nEXIT\n", [("ISA-14", 1)]),
        ("JUMP -1, 1\nEXIT\n", [("ISA-14", 0)]),
    ]
    for src, want in cases:
        assert found(src) == want, src
        if want:
            with pytest.raises(asm.AsmError) as e:
                asm.assemble(src)
            assert sorted((f.check, f.pc) for f in e.value.findings) == want
            assert all(f.rule == "TOP-" + f.check for f in e.value.findings)


GUIDE_CASES = {6: [("ISA-14", 1)], 7: [("ISA-14", 2)], 8: [("ISA-6", 2)], 9: [("ISA-7", 2)]}


def test_rule_guide_programs():
    """[TOP-ISA-6], [TOP-ISA-7], [TOP-ISA-14]: the guide's GEMV and ReLU
    programs are accepted; its cases 6 to 9 are rejected with the rule each
    breaks and accepted with that rule waived. Also the theory of
    operation's case A (at the [TOP-HAZ-3] limit) and case B (breaks it)."""
    assert asm.assemble(spec_cases.gemv()).findings == []
    for n in (1, 2, 5, 2048):
        assert asm.assemble(spec_cases.relu_loop(n)).findings == [], n
    cases = spec_cases.jump_cases()
    assert set(cases) == set(GUIDE_CASES)
    for k, want in GUIDE_CASES.items():
        with pytest.raises(asm.AsmError) as e:
            asm.assemble(cases[k])
        assert sorted((f.check, f.pc) for f in e.value.findings) == want, k
        prog = asm.assemble(cases[k], allow={c for c, _ in want})
        assert sorted((f.check, f.pc) for f in prog.findings) == want
    assert asm.assemble(spec_cases.theory_case("A")).findings == []
    assert found(spec_cases.theory_case("B")) == [("HAZ-3", 3)]
    assert found(spec_cases.isa2_case()) == [("illegal", 1)]


def test_rule_waivers():
    """Each waiver lets exactly its rule through and still reports it."""
    m = "MOV GRF_A[0], EVEN_BANK\n"
    progs = {
        "HAZ-3": "MOV GRF_A[1], EVEN_BANK\nADD GRF_B[0], GRF_A[1], GRF_A[1]\nEXIT\n",
        "ISA-6": m + m + "JUMP -1, 1\n" + m + "JUMP -4, 1\nEXIT\n",
        "ISA-7": m + "JUMP -1, 1\nJUMP -2, 0\nEXIT\n",
        "ISA-14": m + "JUMP -5, 1\nEXIT\n",
        "illegal": m + "MOV GRF_B[0], EVEN_BANK\nEXIT\n",
    }
    assert set(progs) == set(asm.WAIVABLE)
    for rule, src in progs.items():
        prog = asm.assemble(src, allow={rule})
        assert [f.check for f in prog.findings] == [rule]
        for other in set(asm.WAIVABLE) - {rule}:
            with pytest.raises(asm.AsmError) as e:
                asm.assemble(src, allow={other})
            assert [f.check for f in e.value.findings] == [rule]
    # two rules broken: each waiver alone isn't enough
    both = "MOV GRF_A[1], EVEN_BANK\nADD GRF_B[0], GRF_A[1], GRF_A[1]\nJUMP -0, 1\nEXIT\n"
    for one in ("HAZ-3", "ISA-14"):
        with pytest.raises(asm.AsmError):
            asm.assemble(both, allow={one})
    assert {f.check for f in asm.assemble(both, allow={"HAZ-3", "ISA-14"}).findings} == {"HAZ-3", "ISA-14"}
    with pytest.raises(ValueError):
        asm.assemble("EXIT\n", allow={"HAZ-6"})       # not a check the assembler makes
