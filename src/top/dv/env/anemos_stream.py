"""The host command streams of a translated kernel, for ANEMOS and for
bankside. Owner: DV.

Written to the system testplan, "ANEMOS kernel translation (VER-2)"
(src/top/dv/README.md), and the unit testplan's "Translator, streams and
runner", from the spec only. Pure Python, no ANEMOS: the runner renders the
ANEMOS stream into ANEMOS's command file with the constants ANEMOS's headers
give (anemos_runner.py).

- **ANEMOS's** stream: the host loads (GRF entries, SRF entries, then the
  CRF), then one PIM command per cycle ([TOP-ISA-12]), including one per
  JUMP fetch ([TOP-ISA-4]) and one per cycle of a `NOP n`. A command that
  stores is a WR, every other an RD; a command whose instruction reads a
  bank carries the column's 16 lanes. A host GRF write takes 4 bus cycles,
  and nothing comes in them: a PIM command inside them cancels the write
  (probe D17).
- **bankside's** stream: the configuration writes ([TOP-IF-10]: the same
  register loads, then the CRF), then one trigger per bankside slot of the
  translated kernel ([TOP-ISA-4]: none for a JUMP), with the (row, column)
  ANEMOS used for the same instruction ([TOP-ARCH-6]); the inserted NOP
  slots get the addresses the translation drew from the seed.
"""
from __future__ import annotations

from dataclasses import dataclass

import anemos_translate as at

GRF_WRITE_CYCLES = 4      # D17: a host GRF write's bus cycles (pch_driver: 256 bits on a 64-bit DQ)
IDLE_BEFORE_RUN = 4       # cycles between the last host write and the first PIM command
# [TOP-IF-9] (interfaces.md): cfg_wr_sel codes
CFG_SEL = {"GRF_A": 0, "GRF_B": 1, "SRF_M": 2, "SRF_A": 3, "CRF": 7}
LOAD_ORDER = ("GRF_A", "GRF_B", "SRF_M", "SRF_A")


@dataclass
class HostWrite:
    cycle: int                 # ANEMOS: the command's cycle; bankside: the order only
    file: str                  # GRF_A, GRF_B, SRF_M, SRF_A, CRF
    idx: int
    data: object               # 16 lanes (GRF), a 16-bit value (SRF), a 32-bit word (CRF)


@dataclass
class PimCmd:
    cycle: int
    bank: int                  # 0 even, 1 odd: the bus the load is on, or the store comes from
    row: int
    col: int
    store: bool                # WR (a store) or RD
    load: list | None          # the lanes the instruction reads from the bank, if it does
    step: at.Step              # the step of the ANEMOS run this command is


@dataclass
class AnemosStream:
    host: list
    pim: list
    end: int                   # the cycle after the last command

    def text(self) -> str:
        """For logs and review pages, not ANEMOS's format."""
        out = [f"{h.cycle:5d} host {h.file}[{h.idx}]" for h in self.host]
        for c in self.pim:
            what = "WR" if c.store else "RD"
            out.append(f"{c.cycle:5d} {what} bank {c.bank} row {c.row} col {c.col} "
                       f"PC {c.step.pc} {c.step.kind}" + (" +load" if c.load else ""))
        return "\n".join(out)


@dataclass
class Trigger:
    row: int
    col: int
    pc: int                    # the bankside PC of the slot
    orig: int | None           # the kernel's PC, None for an inserted NOP's slot


@dataclass
class BanksideStream:
    cfg: list                  # HostWrite, in order: register loads, then CRF[0..]
    triggers: list
    bank_init: dict            # (bank, row, col) -> 16 lanes


def _loads(kernel: at.Kernel):
    return sorted(kernel.regs.items(), key=lambda kv: (LOAD_ORDER.index(kv[0][0]), kv[0][1]))


def anemos_stream(tr: at.Translation, stores=None) -> AnemosStream:
    """ANEMOS's stream for a translated kernel. `stores` (from an earlier run
    of the same stream, see anemos_runner.py) give the data of a column read
    after a store to it; `pim-cores` has no bank of its own (probe D24)."""
    assert tr.ok, tr.reasons
    host, cyc = [], 1
    for (f, i), v in _loads(tr.kernel):
        host.append(HostWrite(cyc, f, i, v))
        cyc += GRF_WRITE_CYCLES if f.startswith("GRF") else 1
    for i, w in enumerate(tr.kernel.words):
        host.append(HostWrite(cyc, "CRF", i, w))
        cyc += 1
    cyc += IDLE_BEFORE_RUN
    t0 = cyc
    stores = sorted(stores or [], key=lambda s: s[0])
    pim, k = [], 0
    for s in tr.anemos:
        c = t0 + s.n
        if s.kind == "jump":
            pim.append(PimCmd(c, 0, 0, 0, False, None, s))
            continue
        row, col = tr.addresses[k]
        k += 1
        a = at.access(tr.base_words[s.pc]) if s.kind == "exec" else None
        bank, store, load = 0, False, None
        if a and a.bank_store is not None:
            bank, store = a.bank_store, True
        if a and a.bank_read is not None:
            bank = a.bank_read
            key = (bank, row, col)
            load = tr.bank_init[key]
            for sc, skey, lanes in stores:
                if sc < c and skey == key:
                    load = lanes
        pim.append(PimCmd(c, bank, row, col, store, load, s))
    return AnemosStream(host, pim, t0 + len(tr.anemos))


def bankside_stream(tr: at.Translation) -> BanksideStream:
    """bankside's stream for a translated kernel: configuration writes, then
    one trigger per slot of tr.bankside."""
    assert tr.ok, tr.reasons
    cfg = [HostWrite(n, f, i, v) for n, ((f, i), v) in enumerate(_loads(tr.kernel))]
    cfg += [HostWrite(len(cfg) + i, "CRF", i, w) for i, w in enumerate(tr.words)]
    trig, k, j = [], 0, 0
    for s in tr.bankside:
        o = tr.orig[s.pc]
        if o is None:
            row, col = tr.nop_addresses[j]
            j += 1
        else:
            row, col = tr.addresses[k]
            k += 1
        trig.append(Trigger(row, col, s.pc, o))
    return BanksideStream(cfg, trig, {k: list(v) for k, v in tr.bank_init.items()})


def lanes_to_int(lanes) -> int:
    """16 lanes -> one 256-bit value, lane l in bits 16l+15..16l (the
    cfg_wr_data and bank data layout)."""
    return sum((v & 0xFFFF) << (16 * i) for i, v in enumerate(lanes))
