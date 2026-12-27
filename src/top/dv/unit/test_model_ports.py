"""The cycle-level model's ports: configuration writes, debug reads, the
bank ports, the v1 bank model, and the GRF_B read ports. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_cycle.py,
test_model_hazards.py, test_model_ports.py (#115)". Expected values are
written here from interfaces.md's rules ([TOP-IF-2], [TOP-IF-3],
[TOP-IF-5] to [TOP-IF-12]) and the theory of operation's ([TOP-ARCH-6],
[TOP-ARCH-8], [TOP-ARCH-10]).
"""
import pytest

import asm
import model_cycle_cases as mcc
from bank import Bank
from cycle_util import lane0, load, rule_reports
from harness import Harness
from model import BankRead, BankWrite, CycleOut, Model
from model_util import pack

f16 = mcc.fp16
TRIG = dict(trig_valid=1, trig_row=0, trig_col=3)

# [TOP-IF-9], written from interfaces.md's table: select -> (entries, width)
FILES = {0: (8, 256), 1: (8, 256), 2: (8, 16), 3: (8, 16), 7: (32, 32)}
ALL_ONES = (1 << 256) - 1


def test_cfg_writes(rng):
    """[TOP-IF-5], [TOP-IF-9], [TOP-IF-10]: every select 0 to 7 x index 0
    to 31 while idle. A valid entry takes cfg_wr_data[W-1:0] at the end of
    the cycle, the bits above W ignored; select 4 to 6, and index 8 to 31
    of a GRF or SRF, change nothing (not modulo 8). The written flag is set
    only by a write that takes effect (a debug read of an entry never
    written returns None). One write port per file: one write per cycle
    ([TOP-ARCH-4])."""
    h = Harness()
    written = {}
    for sel in range(8):
        for idx in range(32):
            data = rng.getrandbits(256) | (1 << 255)        # bits above every W set
            o = h.step(cfg_wr_en=1, cfg_wr_sel=sel, cfg_wr_idx=idx, cfg_wr_data=data)
            ok = sel in FILES and idx < FILES[sel][0]
            if ok:
                w = FILES[sel][1]
                assert o.rf_write is not None and o.rf_write.data == data & ((1 << w) - 1), (sel, idx)
                written[(sel, idx)] = data & ((1 << w) - 1)
            else:
                assert o.rf_write is None, (sel, idx)
    for sel in range(8):
        for idx in range(32):
            want = written.get((sel, idx), 0)
            assert h.read(sel, idx) == want, (sel, idx)
    # a fresh model: flags clear; set only by a write that takes effect
    h = Harness()
    h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=9, cfg_wr_data=1)      # index 9: nothing
    h.step(cfg_wr_en=1, cfg_wr_sel=5, cfg_wr_idx=1, cfg_wr_data=1)      # select 5: nothing
    assert h.read(0, 1) is None
    h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=1, cfg_wr_data=7)
    assert h.read(0, 1) == 7
    assert h.reports == []


def test_cfg_ignored():
    """[TOP-IF-8], [TOP-IF-6]: a configuration write in a cycle with busy = 1
    or trig_valid = 1 is ignored, for every select, and makes one
    [TOP-IF-6] report; an S5 write in that cycle goes ahead (to the same
    entry too). interfaces.md's worked case: a kernel's last trigger in
    cycle c, a write of SRF_A[0] in c + 2 and c + 4 is ignored, in c + 5
    it takes effect; the first trigger's cycle (busy = 0) ignores it too."""
    for sel in FILES:
        h = Harness()
        h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\nEXIT").words)
        load(h, "SRF_M[0]", f16(2.0))
        t = h.model.cycle
        o = h.step(cfg_wr_en=1, cfg_wr_sel=sel, cfg_wr_idx=5, cfg_wr_data=5, **TRIG)  # first trigger: busy 0
        assert o.busy == 0 and (o.rf_write is None or o.rf_write.source != "cfg")
        o = h.step(cfg_wr_en=1, cfg_wr_sel=sel, cfg_wr_idx=5, cfg_wr_data=5)          # busy 1
        assert o.busy == 1 and o.rf_write is None
        h.drain()
        assert rule_reports(h) == [("TOP-IF-6", t), ("TOP-IF-6", t + 1)]
        assert h.read(sel, 5) is None

    # the S5 write goes ahead in the cycle of an ignored write to the same entry
    h = Harness()
    h.program(asm.assemble("MOV SRF_A[0], SRF_M[0]\nEXIT").words)
    load(h, "SRF_M[0]", f16(2.0))
    load(h, "SRF_A[0]", f16(1.0))
    h.step(**TRIG)
    h.step(**TRIG)
    for _ in range(2):
        h.step()
    o = h.step(cfg_wr_en=1, cfg_wr_sel=3, cfg_wr_idx=0, cfg_wr_data=0x5555, dbg_rd_sel=3, dbg_rd_idx=0)
    assert o.rf_write is not None and o.rf_write.source == "S5" and o.rf_write.data == f16(2.0)
    assert o.dbg_rd_data == f16(2.0)

    # the worked case: c + 2 and c + 4 ignored, c + 5 takes effect
    for d, took in [(2, False), (4, False), (5, True)]:
        h = Harness()
        h.program(asm.assemble("MOV GRF_A[0], SRF_M[0]\nEXIT").words)
        load(h, "SRF_M[0]", f16(2.0))
        load(h, "SRF_A[0]", f16(1.0))
        h.step(**TRIG)
        c = h.model.cycle
        h.step(**TRIG)                                       # the last trigger, cycle c
        for _ in range(d - 1):
            h.step()
        assert h.model.cycle == c + d
        o = h.step(cfg_wr_en=1, cfg_wr_sel=3, cfg_wr_idx=0, cfg_wr_data=0x4400)
        assert o.busy == int(not took)
        nxt = h.step(dbg_rd_sel=3, dbg_rd_idx=0)
        assert nxt.dbg_rd_data == (0x4400 if took else f16(1.0)), d
        assert len(rule_reports(h)) == int(not took)


def test_dbg_reads(rng):
    """[TOP-IF-11], [TOP-IF-12], [TOP-IF-9]: every select and index: the
    entry zero-extended above W; 0 for an unused select or index; None for
    an entry never written. Write-through ([TOP-HAZ-1]): in the cycle of an
    S5 write and of a configuration write that takes effect, the value being
    written; not that of an ignored one."""
    h = Harness()
    vals = {}
    for sel, (n, w) in FILES.items():
        for idx in range(n):
            if rng.random() < 0.7:
                vals[(sel, idx)] = rng.getrandbits(w)
                h.step(cfg_wr_en=1, cfg_wr_sel=sel, cfg_wr_idx=idx, cfg_wr_data=vals[(sel, idx)])
    for sel in range(8):
        for idx in range(32):
            got = h.read(sel, idx)
            if sel in FILES and idx < FILES[sel][0]:
                assert got == vals.get((sel, idx)), (sel, idx)
            else:
                assert got == 0, (sel, idx)
    # write-through: a configuration write that takes effect, then an S5 write
    o = h.step(cfg_wr_en=1, cfg_wr_sel=1, cfg_wr_idx=0, cfg_wr_data=0x5555, dbg_rd_sel=1, dbg_rd_idx=0)
    assert o.dbg_rd_data == 0x5555
    h.program(asm.assemble("MOV GRF_B[0], GRF_A[1]\nEXIT").words)
    h.step(cfg_wr_en=1, cfg_wr_sel=0, cfg_wr_idx=1, cfg_wr_data=0x7777)
    outs = [h.step(dbg_rd_sel=1, dbg_rd_idx=0, **TRIG) for _ in range(2)]
    outs += [h.step(dbg_rd_sel=1, dbg_rd_idx=0, cfg_wr_en=1, cfg_wr_sel=1, cfg_wr_idx=0, cfg_wr_data=0x1111)
             for _ in range(4)]
    # the MOV issued in outs[0]'s cycle writes in its S5 cycle, 4 later
    assert [o.dbg_rd_data for o in outs] == [0x5555] * 4 + [0x7777, 0x7777]
    assert outs[4].rf_write.source == "S5"


def test_bank_ports():
    """[TOP-ARCH-6], [TOP-IF-2]: bank_rd in the S1 cycle, with the trigger's
    row and column and the bank the source names; none for a slot without
    a bank source. [TOP-ARCH-8], [TOP-IF-3]: bank_wr in the S5 cycle with
    the store's own trigger's address, with other columns on the later
    triggers and with no trigger in the S5 cycle."""
    h = Harness()
    h.program(asm.assemble("MOV GRF_A[0], EVEN_BANK\nMOV GRF_B[0], ODD_BANK\nMOV EVEN_BANK, GRF_A[1]\n"
                           "MOV ODD_BANK, GRF_B[1]\nMOV GRF_A[2], SRF_M[0]\nNOP 3\nEXIT").words)
    load(h, "GRF_A[1]", f16(0.5))
    load(h, "GRF_B[1]", f16(0.25))
    load(h, "SRF_M[0]", f16(1.0))
    for s in (0, 1):
        for r in range(4):
            for c in range(8):
                h.bank.preload(s, r, c, pack([r * 8 + c] * 16))
    addr = [(1, 2), (2, 5), (3, 1), (0, 7), (1, 1), (2, 2), (3, 3), (0, 0), (1, 6)]
    outs = [h.step(trig_valid=1, trig_row=r, trig_col=c) for r, c in addr]
    for _ in range(6):
        outs.append(h.step())
    assert outs[0].bank_rd == BankRead(0, 1, 2) and outs[1].bank_rd == BankRead(1, 2, 5)
    assert all(o.bank_rd is None for o in outs[2:])
    wr = [(k, o.bank_wr) for k, o in enumerate(outs) if o.bank_wr is not None]
    assert wr == [(6, BankWrite(0, 3, 1, pack([f16(0.5)] * 16))),
                  (7, BankWrite(1, 0, 7, pack([f16(0.25)] * 16)))]
    assert h.bank.column(0, 3, 1) == pack([f16(0.5)] * 16)
    # a store whose S5 cycle has no trigger
    h = Harness()
    h.program(asm.assemble("MOV EVEN_BANK, GRF_A[1]\nEXIT").words)
    load(h, "GRF_A[1]", f16(0.5))
    outs = [h.step(trig_valid=1, trig_row=9, trig_col=4)] + [h.step() for _ in range(5)]
    assert [k for k, o in enumerate(outs) if o.bank_wr] == [4]
    assert (outs[4].bank_wr.row, outs[4].bank_wr.col) == (9, 4)


def test_bank_model():
    """bank.py alone ([TOP-IF-2], [TOP-IF-3], [TOP-IF-13] item 2): the data
    comes in the cycle after the request; a write is applied before the
    read sampled on the same edge, same bank or not; enables 0 (None) are
    ignored; a write up to and including the first reset cycle is ignored."""
    b = Bank()
    b.preload(0, 1, 2, 11)
    b.preload(1, 1, 2, 22)
    b.edge(CycleOut(defined=True, bank_rd=BankRead(0, 1, 2)))
    assert b.data_out() == 11
    b.edge(CycleOut(defined=True))
    assert b.data_out() is None
    # write and read of the same column on one edge: the write first
    b.edge(CycleOut(defined=True, bank_rd=BankRead(0, 1, 2), bank_wr=BankWrite(0, 1, 2, 33)))
    assert b.data_out() == 33
    # different banks on one edge: both taken
    b.edge(CycleOut(defined=True, bank_rd=BankRead(1, 1, 2), bank_wr=BankWrite(0, 1, 2, 44)))
    assert b.data_out() == 22 and b.column(0, 1, 2) == 44
    # before the first reset has ended: the write is ignored
    b.edge(CycleOut(defined=False, bank_wr=BankWrite(1, 1, 2, 55)))
    assert b.column(1, 1, 2) == 22
    with pytest.raises(KeyError):
        b.edge(CycleOut(defined=True, bank_rd=BankRead(0, 9, 9)))


def test_three_grfb_ports():
    """[TOP-ARCH-10]: GRF_B has three read ports: two S2 source reads and
    MAC's S4 accumulator read can name three different entries in one
    cycle. A MAC into GRF_B[0], then 2 slots later `ADD GRF_A[0], GRF_B[1],
    GRF_B[2]` (and the MUL): in the ADD's S2 cycle the MAC reads GRF_B[0]
    in S4; each read gets its own entry, also with an S5 write to one of
    them in that cycle (write-through to that port only)."""
    for second in ("ADD GRF_A[0], GRF_B[1], GRF_B[2]", "MUL GRF_A[0], GRF_B[1], GRF_B[2]"):
        for with_write in (False, True):
            pre = "MOV GRF_B[2], SRF_M[1]" if with_write else "MOV GRF_A[5], SRF_M[1]"
            prog = [pre, "MAC GRF_B[0], GRF_A[1], SRF_M[0]", "NOP 1", second, "EXIT"]
            h = Harness()
            h.program(asm.assemble("\n".join(prog), allow=("HAZ-3",)).words)
            for i, v in enumerate([1.0, 2.0, 3.0]):
                load(h, f"GRF_B[{i}]", f16(v))
            load(h, "GRF_A[1]", f16(0.5))
            load(h, "SRF_M[0]", f16(1.0))
            load(h, "SRF_M[1]", f16(8.0))
            outs = h.run([(0, 0)] * 5)
            outs = h.outs[-12:]
            cyc = [o for o in outs if any(r.stage == "S4" for r in o.operand_reads)
                   and any(r.stage == "S2" and r.pc == 3 for r in o.operand_reads)]
            assert len(cyc) == 1, (second, with_write)
            o = cyc[0]
            got = {(r.stage, str(x)): lane0(v) for r in o.operand_reads for x, v in zip(r.operands, r.values)}
            assert got == {("S4", "GRF_B[0]"): f16(1.0), ("S2", "GRF_B[1]"): f16(2.0),
                           ("S2", "GRF_B[2]"): f16(8.0 if with_write else 3.0)}, (second, with_write)
            assert (o.rf_write is not None and o.rf_write.file == "GRF_B") == with_write
