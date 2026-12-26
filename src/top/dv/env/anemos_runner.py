"""Runs a translated kernel on the pinned local ANEMOS build and returns its
bank writes, in order. Owner: DV. Local only: ANEMOS isn't built in CI.

The route is ANEMOS's own pseudo-channel simulator `pim-cores`, driven by a
command file DV writes (the `.sci0` route of the unit testplan's runner
paragraph). #112 built it and ran a kernel on it, and the #116 probes drove
it on every difference row, so the route is proven; ANEMOS's default
configuration has one unit per pseudo-channel, so `pim-cores` is one unit.
The plan's first choice, a C++ testbench of DV's around one `imc_core`, would
add code of DV's between ANEMOS and the check for no gain (see the PR of
#118). The build is src/top/dv/anemos/fetch_build.sh.

    res = run(tr)                                 # tr: an anemos_translate.Translation, tr.ok
    res.status                                    # "ok", "excluded" (NaN time-out) or "failed"
    res.writes                                    # [BankWrite(bank, row, col, lanes, cycle)], in order

- Every run has a time limit (`timeout`, seconds). ANEMOS's model doesn't
  finish a run in which a NaN reaches a MUL, a MAD or an SRF_A operand of
  an ADD (probe D4). A run that hits the limit is an exclusion only when
  `nan_check(tr)` says the reference model shows such a NaN; any other
  time-out is a failure. `nan_check` is the interface #119 wires to the
  reference model: a callable taking the Translation and returning
  (True, detail) or (False, detail). Without it every time-out is a failure.
- `pim-cores` has no bank: each read's data comes from the command file.
  The runner keeps the bank: a column read after a store to it gets the
  stored lanes. The stores are known only once ANEMOS has run, so the
  stream is run again with them until the loads no longer change (at most
  one more run per store).
- Each run checks that ANEMOS's decoder saw the PC and the word the
  translation's run of ANEMOS predicts at every command, and that a store
  is on the bank bus at every WR command (the bus ANEMOS drives in a
  store's own cycle, probe D24). A mismatch is a RunnerError: a finding
  against the spec's description of ANEMOS or against this code.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import anemos_stream as ast
import anemos_translate as at

ANEMOS_DIR = Path(__file__).resolve().parents[1] / "anemos"
BUILD = ANEMOS_DIR / "sim" / "build"
RUNS = ANEMOS_DIR / "sim" / "run" / "kernels"
SIGNALS = ["RD", "WR", "PC", "instr", "even_bus", "odd_bus"]
EXTRA_IDLE = 8               # cycles after the last command, so pipelined writes complete
DEFAULT_TIMEOUT = 10.0       # seconds; normal runs take well under 1 s (probe D4 used 10 s)


def _probe_lib():
    p = str(ANEMOS_DIR / "probes")
    if p not in sys.path:
        sys.path.insert(0, p)
    import probe_lib
    return probe_lib


def available() -> tuple[bool, str]:
    """Whether the ANEMOS build is there, and if not, why."""
    for b in ("pim-cores", "layout"):
        if not (BUILD / b).exists():
            return False, f"no ANEMOS build ({BUILD / b} missing): run src/top/dv/anemos/fetch_build.sh"
    return True, ""


class RunnerError(Exception):
    """ANEMOS did something other than what the spec says it does, or
    pim-cores failed."""


@dataclass
class BankWrite:
    bank: int                  # 0 EVEN_BANK, 1 ODD_BANK
    row: int
    col: int
    lanes: list
    cycle: int                 # ANEMOS's cycle (for logs only: VER-2 compares the order)

    def key(self):
        return (self.bank, self.row, self.col, tuple(self.lanes))


@dataclass
class Result:
    name: str
    status: str                       # "ok", "excluded", "failed"
    writes: list = field(default_factory=list)
    reason: at.Reason | None = None   # "excluded": the nan-timeout reason
    message: str = ""                 # "failed": why
    runs: int = 0                     # pim-cores runs (more than 1: loads after stores)
    folder: Path | None = None


def layout() -> dict:
    """ANEMOS's constants from its headers, after probe_lib has checked the
    guide's numbers against them; and the stream's assumptions."""
    L = _probe_lib().layout()
    if L["DQ_CLK"] > ast.GRF_WRITE_CYCLES:
        raise RunnerError(f"a host GRF write takes {L['DQ_CLK']} cycles, the stream leaves {ast.GRF_WRITE_CYCLES}")
    if L["RO_STA"] - L["RO_END"] != at.ANEMOS_ROW_BITS or L["CO_STA"] - L["CO_END"] + 1 != at.COL_BITS:
        raise RunnerError("ANEMOS's row or column field isn't the width the translator assumes")
    return L


def sci0(stream: ast.AnemosStream, L: dict) -> str:
    """ANEMOS's command file: `cycle address command [data...]` per line.
    Row MSB 1: a host register-file write (file in the row, entry in the
    column, [TOP-IF-9]'s ANEMOS codes); row MSB 0: a PIM command."""
    pl = _probe_lib()
    lines = []
    for h in stream.host:
        addr = (1 << L["RO_STA"]) | (pl.HOST_FILE[h.file] << L["RO_END"]) | (h.idx << L["CO_END"])
        data = pl.to_words(h.data) if h.file.startswith("GRF") else [h.data & (0xFFFF if h.file.startswith("SRF") else 0xFFFFFFFF)]
        lines.append(f"{h.cycle} 0x{addr:x} WR" + "".join(f" 0x{d:x}" for d in data))
    for c in stream.pim:
        addr = (c.row << L["RO_END"]) | (c.bank << L["BA_END"]) | (c.col << L["CO_END"])
        data = pl.to_words(c.load) if c.load else []
        lines.append(f"{c.cycle} 0x{addr:x} {'WR' if c.store else 'RD'}" + "".join(f" 0x{d:x}" for d in data))
    # A trailing command that does nothing (RD in host mode) keeps the
    # simulation running until every pipelined write is done (as the probes).
    lines.append(f"{stream.end + EXTRA_IDLE} 0x{1 << L['RO_STA']:x} RD")
    return "\n".join(lines) + "\n"


def _one(name: str, stream: ast.AnemosStream, L: dict, timeout: float):
    folder = RUNS / name
    (folder / "inputs" / "SystemC").mkdir(parents=True, exist_ok=True)
    (folder / "inputs" / "results").mkdir(parents=True, exist_ok=True)
    (folder / "pch_wave.vcd").unlink(missing_ok=True)
    (folder / "inputs" / "SystemC" / f"{name}.sci0").write_text(sci0(stream, L))
    sim = subprocess.run([str(BUILD / "pim-cores"), name], cwd=folder, capture_output=True, text=True,
                         env={**os.environ, "SYSTEMC_DISABLE_COPYRIGHT_MESSAGE": "1"}, timeout=timeout)
    if sim.returncode != 0:
        raise RunnerError(f"pim-cores exited {sim.returncode} on {name}:\n{sim.stdout}{sim.stderr}")
    import nop_exit
    rows = nop_exit.read_vcd(folder / "pch_wave.vcd", SIGNALS)
    # For review-page images (the waves tool reads FST only), as the probes do.
    if shutil.which("vcd2fst"):
        (folder / "pch_wave.fst").unlink(missing_ok=True)
        subprocess.run(["vcd2fst", "pch_wave.vcd", "pch_wave.fst"], cwd=folder, check=True, capture_output=True)
    return rows, folder


def _check_and_collect(tr: at.Translation, stream: ast.AnemosStream, rows: list) -> list:
    """The decoder's (PC, word) at each command against the prediction; the
    store at each WR command. Returns the bank writes in order."""
    pl = _probe_lib()
    bad, writes = [], []
    for c in stream.pim:
        r = rows[c.cycle]
        s = c.step
        # During a NOP's later cycles the PC already holds the next one (ctrl_model, D6).
        want_pc = s.pc if s.kind != "wait" else (s.pc + 1) % at.CRF_ENTRIES
        if s.kind != "wait" and (r["PC"], r["instr"]) != (want_pc, tr.kernel.words[s.pc]):
            bad.append(f"cycle {c.cycle} ({s.kind}): decoder at PC {r['PC']} word 0x{(r['instr'] or 0):08X}, "
                       f"predicted PC {want_pc} word 0x{tr.kernel.words[s.pc]:08X}")
        if s.kind == "wait" and r["PC"] != want_pc:
            bad.append(f"cycle {c.cycle} (NOP wait): decoder at PC {r['PC']}, predicted {want_pc}")
        if c.store:
            lanes = pl.from_bus(r["odd_bus" if c.bank else "even_bus"])
            if lanes is None:
                bad.append(f"cycle {c.cycle}: no store on the {'odd' if c.bank else 'even'} bus at a WR command")
            else:
                writes.append(BankWrite(c.bank, c.row, c.col, lanes, c.cycle))
    if bad:
        raise RunnerError(f"{tr.name}: ANEMOS's run differs from the prediction:\n  " + "\n  ".join(bad[:10]))
    return writes


def run(tr: at.Translation, timeout: float = DEFAULT_TIMEOUT, nan_check=None, name: str | None = None) -> Result:
    """Runs translated kernel `tr` on ANEMOS. See the module's docstring."""
    if not tr.ok:
        raise ValueError(f"{tr.name} wasn't translated: {[str(r) for r in tr.reasons]}")
    ok, why = available()
    if not ok:
        raise RunnerError(why)
    L = layout()
    name = name or "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in tr.name)
    stores, runs = None, 0
    n_store = sum(1 for c in ast.anemos_stream(tr).pim if c.store)
    while True:
        stream = ast.anemos_stream(tr, stores)
        runs += 1
        try:
            rows, folder = _one(name, stream, L, timeout)
        except subprocess.TimeoutExpired:
            msg = f"pim-cores didn't finish {tr.name} in {timeout:g} s ({stream.end} cycles of commands)"
            if nan_check is not None:
                nan, detail = nan_check(tr)
                if nan:
                    return Result(tr.name, "excluded", reason=at.Reason("nan-timeout", detail=detail),
                                  message=msg, runs=runs)
                return Result(tr.name, "failed", message=f"{msg}; the reference model shows no NaN into "
                                                          f"MUL, MAD or an SRF_A operand of ADD ({detail})", runs=runs)
            return Result(tr.name, "failed", message=f"{msg}; no reference model to classify it (nan_check, #119)",
                          runs=runs)
        writes = _check_and_collect(tr, stream, rows)
        new = [(w.cycle, (w.bank, w.row, w.col), w.lanes) for w in writes]
        again = ast.anemos_stream(tr, new)
        if [c.load for c in again.pim] == [c.load for c in stream.pim]:
            return Result(tr.name, "ok", writes, runs=runs, folder=folder)
        if runs > n_store + 1:
            raise RunnerError(f"{tr.name}: the loads didn't settle in {runs} runs")
        stores = new
