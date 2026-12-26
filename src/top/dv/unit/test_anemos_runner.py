"""Tests of the ANEMOS runner (#118). Owner: DV. Marker `anemos`: they need
the local ANEMOS build (src/top/dv/anemos/fetch_build.sh) and skip
themselves without it, so CI runs none of them.

Plan: src/top/dv/unit_testplan.md, "test_anemos_runner.py". Expected values
come from the spec: [TOP-ISA-4] and the guide's `JUMP -1, 2` worked case
(7 ANEMOS commands, 4 bankside slots), [TOP-ISA-12] (`NOP n` lasts n
commands in ANEMOS), [TOP-ARCH-6]/[TOP-ARCH-8] (a store goes to its own
command's row and column, on the bank its dst names), and the VER-2 row on
NaNs (a time-out is an exclusion only with the model's NaN verdict).
"""
import random

import pytest

import anemos_runner as ar
import anemos_stream as ast
import anemos_translate as at
import spec_cases
from anemos_util import finite, kernel

OK, WHY = ar.available()
pytestmark = [pytest.mark.anemos, pytest.mark.skipif(not OK, reason=WHY)]

HANG_S = 3.0            # the NaN runs never finish (probe D4); normal runs take < 1 s


def _tr(name, lines, **kw):
    tr = at.translate(kernel(name, lines, **kw), random.Random(1))
    assert tr.ok, [str(r) for r in tr.reasons]
    return tr


def test_runner_nop_exit():
    """A NOP and EXIT kernel runs and makes no bank write."""
    res = ar.run(_tr("rt_nop_exit", ["NOP 1", "EXIT"]))
    assert (res.status, res.writes) == ("ok", [])


def test_runner_store(rng):
    """A load and a store of known data: one bank write, at the store's
    command's address, on the bank its dst names, with the data; both banks."""
    x = [finite(rng) for _ in range(16)]
    y = [finite(rng) for _ in range(16)]
    regs = {("GRF_A", 3): x, ("GRF_B", 5): y}
    tr = _tr("rt_store", ["MOV EVEN_BANK, GRF_A[3]", "MOV ODD_BANK, GRF_B[5]", "EXIT"], regs=regs,
             addresses=[(4097, 17), (33, 30), (0, 0)])
    res = ar.run(tr)
    assert res.status == "ok"
    assert [w.key() for w in res.writes] == [(0, 4097, 17, tuple(x)), (1, 33, 30, tuple(y))]


def test_runner_load_store(rng):
    """Data loaded from a bank column, through an ADD, stored: the bank
    column the runner gave is what ANEMOS computed with; a column read after
    a store to it gets the stored lanes (the runner's bank, pim-cores has
    none), here three passes of a loop doubling one column."""
    col = [0x3C00 + i for i in range(16)]                    # 1.0, 1.0009765625, ...
    lines = ["MOV GRF_A[0], EVEN_BANK", "NOP 1", "ADD GRF_A[1], GRF_A[0], GRF_A[0]", "NOP 1",
             "MOV EVEN_BANK, GRF_A[1]", "NOP 3", "JUMP -6, 2", "EXIT"]
    a = (100, 7)
    addrs = [a, (0, 0), a, (0, 0), a, (0, 0), (0, 0), (0, 0)] * 3 + [(0, 0)]
    tr = _tr("rt_double", lines, addresses=addrs, bank={(0, 100, 7): col})
    res = ar.run(tr)
    assert res.status == "ok" and res.runs >= 2
    want = [[v + (k << 10) for v in col] for k in (1, 2, 3)]   # x 2, 4, 8: exponent + 1 each pass
    assert [w.key() for w in res.writes] == [(0, 100, 7, tuple(v)) for v in want]


def test_runner_jump_commands():
    """The guide's `JUMP -1, 2` program takes 7 ANEMOS commands and 4
    bankside slots ([TOP-ISA-4]); ANEMOS's decoder sees the PCs predicted
    (the runner checks every command) and stores at the MOVs' commands."""
    prog = spec_cases.jump_loop_case().replace("MOV GRF_A[0], EVEN_BANK", "MOV EVEN_BANK, GRF_A[0]")
    tr = _tr("rt_jump", prog.splitlines(), addresses=[(1, 1), (2, 2), (3, 3), (4, 4)])
    assert len(tr.anemos) == 7
    assert len(ast.bankside_stream(tr).triggers) == 4
    res = ar.run(tr)
    assert [(w.row, w.col) for w in res.writes] == [(1, 1), (2, 2), (3, 3)]
    an = ast.anemos_stream(tr)
    assert [w.cycle - an.pim[0].cycle for w in res.writes] == [0, 2, 4]


def test_runner_nop_cycles():
    """`NOP 3` in ANEMOS lasts 3 commands at one command per cycle
    ([TOP-ISA-12]): the store after it is on the 4th command."""
    tr = _tr("rt_nop3", ["NOP 3", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], addresses=[(9, 9)] * 5)
    res = ar.run(tr)
    an = ast.anemos_stream(tr)
    assert [w.cycle - an.pim[0].cycle for w in res.writes] == [3]


def test_runner_timeout():
    """A NaN into a MUL: ANEMOS doesn't finish (probe D4). The time-out is
    an exclusion only when the model's verdict (nan_check, #119) says a NaN
    reaches a MUL, MAD or an SRF_A operand of ADD; else a failure; with no
    verdict, a failure."""
    regs = {("GRF_A", 0): [0x7E00] * 16, ("GRF_A", 1): [0x3C00] * 16}
    tr = _tr("rt_nan", ["MUL GRF_A[2], GRF_A[0], GRF_A[1]", "NOP 2", "MOV EVEN_BANK, GRF_A[2]", "EXIT"], regs=regs)
    res = ar.run(tr, timeout=HANG_S)
    assert res.status == "failed" and "nan_check" in res.message
    res = ar.run(tr, timeout=HANG_S, nan_check=lambda t: (True, "NaN into MUL at PC 0"))
    assert res.status == "excluded" and res.reason.key == "nan-timeout"
    rep = at.Exclusions()
    rep.add_translation(tr)
    rep.add(tr.name, res.reason)
    assert rep.excluded == ["rt_nan"] and "nan-timeout" in rep.text()
    res = ar.run(tr, timeout=HANG_S, nan_check=lambda t: (False, "no NaN"))
    assert res.status == "failed" and "shows no NaN" in res.message


def test_runner_catches_wrong_prediction():
    """The runner's own check can fail: a translation whose predicted run
    is wrong (one command's PC changed) is refused with RunnerError."""
    tr = _tr("rt_bad", ["MOV EVEN_BANK, GRF_A[0]", "NOP 1", "EXIT"])
    tr.anemos[1].pc = 0
    with pytest.raises(ar.RunnerError, match="differs from the prediction"):
        ar.run(tr)


def test_runner_layout():
    """The translator's ANEMOS field positions and the probes' (checked
    against ANEMOS's headers by probe_lib.layout) agree."""
    pl = ar._probe_lib()
    ar.layout()
    for f, lsb in pl.FIELD.items():
        key = {"R": "bit15", "A": "bit15", "DST#": "dst_idx", "SRC0#": "src0_idx",
               "SRC1#": "src1_idx"}.get(f, f.lower())
        assert at.A_FIELDS[key][1] == lsb, f


def test_runner_read_write_cycles(monkeypatch):
    """Why `early-read` and `late-read` are exclusions: with them switched
    off, ANEMOS computes what its timing table predicts, not the program
    order the translated kernel keeps. Back-to-back MACs into one
    accumulator: the second reads it in the cycle the first's write lands
    and gets the old value (D21), 1 + 1 = 2.0, not 3.0; one command apart
    more, 3.0. A MAD with a bank operand reads its SRF_A addend at 2, after
    the next command's MOV wrote 8.0 into it at 1: 1 x 1 + 8 = 9.0, not 2.0."""
    real = at._analyse_anemos
    monkeypatch.setattr(at, "_analyse_anemos", lambda *a: [])
    one = [0x3C00] * 16
    mac = {("GRF_B", 0): one, ("SRF_M", 0): 0x3C00}
    for name, lines, regs, want, key in (
            ("rt_macmac", ["MAC GRF_B[0], EVEN_BANK, SRF_M[0]", "MAC GRF_B[0], EVEN_BANK, SRF_M[0]", "NOP 3",
                           "MOV ODD_BANK, GRF_B[0]", "EXIT"], mac, 0x4000, "early-read"),
            ("rt_macnopmac", ["MAC GRF_B[0], EVEN_BANK, SRF_M[0]", "NOP 1", "MAC GRF_B[0], EVEN_BANK, SRF_M[0]",
                              "NOP 3", "MOV ODD_BANK, GRF_B[0]", "EXIT"], mac, 0x4200, None),
            ("rt_madlate", ["MAD GRF_A[0], EVEN_BANK, GRF_A[1], SRF_A[1]", "MOV SRF_A[1], GRF_B[2]", "NOP 3",
                            "MOV EVEN_BANK, GRF_A[0]", "EXIT"],
             {("GRF_A", 1): one, ("SRF_A", 1): 0x3C00, ("GRF_B", 2): [0x4800] * 16}, 0x4880, "late-read")):
        k = kernel(name, lines, regs=regs, bank={})
        tr = at.translate(k, random.Random(1))
        assert tr.ok
        tr.bank_init = {c: one for c in tr.bank_init}
        res = ar.run(tr)
        assert [w.lanes for w in res.writes] == [[want] * 16], name
        found = {r.key for r in real(k, tr.base_words, tr.anemos, tr.addresses)}
        assert found == ({key} if key else set()), (name, found)
