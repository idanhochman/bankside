"""VER-2: the reference model against ANEMOS on a translated kernel. Owner: DV.
Task #119.

Written to the system testplan, "ANEMOS kernel translation (VER-2)"
(src/top/dv/README.md), from the spec only:

- `run_model(tr)`: the translated kernel's bankside stream on the
  cycle-level model with lane masks, through the harness and the v1 bank:
  the configuration writes, the bank columns, one trigger per slot, drain.
- `compare(model_writes, anemos_writes)`: the bank writes as an ordered
  sequence of (bank, row, column, data), lane by lane, where a marked lane
  is skipped and counted, any NaN matches any NaN ([TOP-FP-6]), and 0x0000
  and 0x8000 are equal (ANEMOS's model writes every -0 lane as +0,
  [TOP-FP-5], probes D2 and D27). Any other difference is a mismatch.
- `nan_check(tr)`: the NaN verdict anemos_runner.run takes: whether the
  model shows one of the cases in which ANEMOS's model doesn't finish (the
  VER-2 table's NaN row: a NaN into MUL or MAD, a NaN read from an SRF,
  SRF_M[0] holding a NaN, or a marked lane in one of those places).
- `vs_anemos(tr)`: all three for one kernel, with the result.

    tr = anemos_translate.translate(kernel, rng)
    res = vs_anemos(tr)                  # needs the local ANEMOS build
    res.status                           # "agree", "differ", "excluded", "failed"
    res.cmp.masked_lanes, res.cmp.mismatches
"""
from __future__ import annotations

from dataclasses import dataclass, field

import anemos_runner as ar
import anemos_stream as ast
import anemos_translate as at
import fp16_lane as fp
import model_core as mc
from harness import Harness
from model import Model


# --- the model on a translated kernel ---------------------------------------------
def run_model(tr: at.Translation, masks: bool = True, inorder: bool = False) -> Harness:
    """The translated kernel's bankside stream (anemos_stream.bankside_stream)
    on the model: one reset cycle, the configuration writes in order (GRF
    and SRF loads, then the CRF), the bank columns, one trigger per slot,
    then idle cycles until busy = 0. Returns the harness (`h.outs`,
    `h.reports`, `h.bank_writes()`)."""
    s = ast.bankside_stream(tr)
    h = Harness(Model(inorder=inorder, masks=masks))
    for w in s.cfg:
        h.load(w.file, w.idx, ast.lanes_to_int(w.data) if isinstance(w.data, list) else w.data)
    for (bank, row, col), lanes in s.bank_init.items():
        h.bank.preload(bank, row, col, ast.lanes_to_int(lanes))
    h.run([(t.row, t.col) for t in s.triggers])
    return h


# --- the lane comparison ------------------------------------------------------------
def is_nan(v: int) -> bool:
    return (v & 0x7C00) == 0x7C00 and (v & 0x03FF) != 0


def same_lane(a: int, b: int) -> bool:
    """One lane of a bank write: equal bits; or both NaNs ([TOP-FP-6], NaN
    as a class); or both zeros, whatever their signs ([TOP-FP-5])."""
    if a == b:
        return True
    if is_nan(a) and is_nan(b):
        return True
    return (a & 0x7FFF) == 0 and (b & 0x7FFF) == 0


@dataclass
class Comparison:
    writes: int = 0                     # bank writes compared (pairs)
    lanes: int = 0                      # lanes compared, marked ones included
    masked_lanes: int = 0               # marked lanes, skipped
    masked_differ: int = 0              # of them, those whose values differ (the mask was needed)
    nan_lanes: int = 0                  # lanes where both are NaNs
    zero_sign_lanes: int = 0            # lanes equal only as zeros (0x0000 against 0x8000)
    mismatches: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def _addr(w):
    return (w.sel, w.row, w.col) if hasattr(w, "sel") else (w.bank, w.row, w.col)


def compare(model_writes: list, anemos_writes: list) -> Comparison:
    """The model's bank writes (model.BankWrite: data a 256-bit int, mask
    the lane marks) against ANEMOS's (anemos_runner.BankWrite: 16 lanes),
    in order. Each mismatch names the write, the lane and both values."""
    c = Comparison()
    if len(model_writes) != len(anemos_writes):
        c.mismatches.append(f"{len(model_writes)} bank writes in the model, {len(anemos_writes)} in ANEMOS")
    for n, (m, a) in enumerate(zip(model_writes, anemos_writes)):
        c.writes += 1
        if _addr(m) != _addr(a):
            c.mismatches.append(f"write {n}: model at (bank, row, col) {_addr(m)}, ANEMOS at {_addr(a)}")
            continue
        ml = [int(v) for v in fp.lanes(m.data)]
        for l, (x, y) in enumerate(zip(ml, a.lanes)):
            c.lanes += 1
            if m.mask >> l & 1:
                c.masked_lanes += 1
                c.masked_differ += not same_lane(x, y)
                continue
            if not same_lane(x, y):
                c.mismatches.append(f"write {n} {_addr(m)} lane {l}: model 0x{x:04X}, ANEMOS 0x{y:04X}")
            elif x != y and is_nan(x):
                c.nan_lanes += 1
            elif x != y:
                c.zero_sign_lanes += 1
    return c


# --- the NaN verdict ------------------------------------------------------------------
def _lanes_of(value, operand):
    if value is None:
        return []
    return [int(value)] if operand.kind == "srf" else [int(v) for v in fp.lanes(value)]


def _nan_lanes(value, operand):
    return [l for l, x in enumerate(_lanes_of(value, operand)) if is_nan(x)]


def nan_check(tr: at.Translation, h: Harness | None = None):
    """The VER-2 table's NaN row: (True, detail) if the model shows a case
    in which ANEMOS's model doesn't finish, else (False, detail):

    - a NaN into a MUL or MAD operand, MAD's SRF_A addend included (probe
      D4), which covers ADD's SRF_A operand by the next case;
    - a NaN read from an SRF, by any instruction, MOV included (#119's
      runs: the SRF read port putting out a NaN);
    - SRF_M[0] holding a NaN, read or not (#119's runs);
    - a marked lane in any of these places, since ANEMOS's value there may
      be a NaN the model doesn't have (a negative NaN ANEMOS's ReLU keeps,
      or a value ANEMOS's MOV(RELU) into an SRF doesn't clear).

    The operands and their marks are the model's own reads
    (`CycleOut.operand_reads`); SRF_M[0]'s contents are its writes."""
    h = h or run_model(tr)
    marked = None
    for out in h.outs:
        w = out.rf_write
        if w is not None and (w.file, w.idx) == ("SRF_M", 0):
            if is_nan(w.data):
                return True, f"SRF_M[0] holds a NaN (0x{w.data:04X}, written by {'the host' if w.source == 'cfg' else 'an instruction'})"
            if w.mask and marked is None:
                marked = "SRF_M[0] holds a marked value"
        for r in out.operand_reads:
            op = mc.decode_op(r.word)
            if r.stage != "S2" or op is None:
                continue
            marks = r.marks or (0,) * len(r.operands)
            for o, v, m in zip(r.operands, r.values, marks):
                if op.name not in ("MUL", "MAD") and o.kind != "srf":
                    continue
                where = f"{op.name} at PC {r.pc} (cycle {r.cycle}): {o}"
                nans = _nan_lanes(v, o)
                if nans:
                    what = "NaN read from an SRF by" if o.kind == "srf" and op.name not in ("MUL", "MAD") \
                        else "NaN into"
                    return True, (f"{what} {where} lane(s) {nans[:4]}{'...' if len(nans) > 4 else ''}")
                if m and marked is None:
                    marked = f"marked lane into {where}, marks 0x{m:04X}"
    if marked:
        return True, marked
    return False, "no NaN or marked lane into MUL, MAD, an SRF read or SRF_M[0]"


# --- one kernel --------------------------------------------------------------------------
@dataclass
class VsAnemos:
    name: str
    status: str                       # "agree", "differ", "excluded", "failed"
    cmp: Comparison | None = None
    reason: at.Reason | None = None   # "excluded": why
    message: str = ""
    model_writes: list = field(default_factory=list)
    anemos: ar.Result | None = None


def vs_anemos(tr: at.Translation, timeout: float = ar.DEFAULT_TIMEOUT) -> VsAnemos:
    """The model and ANEMOS on translated kernel `tr` (tr.ok), compared.
    "failed": the model reported a broken rule or an unwritten read on a
    translated kernel, or ANEMOS's run failed."""
    h = run_model(tr)
    if h.reports:
        return VsAnemos(tr.name, "failed", message="the model reports on a translated kernel: "
                        + "; ".join(f"{r.rule} {r.detail}" for r in h.reports[:3]))
    res = ar.run(tr, timeout=timeout, nan_check=lambda t: nan_check(t, h))
    mw = h.bank_writes()
    if res.status == "excluded":
        return VsAnemos(tr.name, "excluded", reason=res.reason, message=res.message, model_writes=mw, anemos=res)
    if res.status != "ok":
        return VsAnemos(tr.name, "failed", message=res.message, model_writes=mw, anemos=res)
    c = compare(mw, res.writes)
    return VsAnemos(tr.name, "agree" if c.ok else "differ", c, model_writes=mw, anemos=res)
