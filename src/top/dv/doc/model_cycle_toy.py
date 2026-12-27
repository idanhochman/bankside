"""Worked examples for model_cycle.md: the cycle-level model's tests traced
on small cases. Owner: DV.

    .venv/bin/python src/top/dv/doc/model_cycle_toy.py

Prints the page's toy tables (Markdown). Each runs the same code the test
runs (cycle_util.run_trace, the test's own stimulus) and prints what the
model drove next to what the spec's table states.
"""
import sys
from pathlib import Path

UNIT = Path(__file__).resolve().parents[1] / "unit"
sys.path[:0] = [str(UNIT), str(UNIT.parent / "env"), str(UNIT.parents[3] / "src" / "common" / "dv" / "env")]

import asm                                          # noqa: E402
import model_cycle_cases as mcc                     # noqa: E402
from cycle_util import lane0, run_trace, rule_reports   # noqa: E402
from harness import Harness                         # noqa: E402
from model_util import FILE_SEL, pack               # noqa: E402
import test_model_cycle as tmc                      # noqa: E402
import test_model_hazards as tmh                    # noqa: E402

import numpy as np                                  # noqa: E402


def dec(bits):
    return f"{float(np.array([bits], dtype=np.uint16).view(np.float16)[0]):g}"


def stage_cells(out):
    return ", ".join(f"{s}: PC {p}" for s, p in out.in_flight) or "–"


def toy_trace(letter):
    tr = mcc.theory_trace(letter)
    h, cyc, outs = run_trace(tr)
    print(f"Program: {tr.program}. Before it: " +
          ", ".join(f"{k if isinstance(k, str) else 'EVEN_BANK col ' + str(k[1])} = {dec(v)}"
                    for k, v in tr.init.items()) + ".")
    print()
    print("| Table cycle | Model cycle | Inputs | S1: slot | In S2 to S5 | S2 reads (model) | "
          "S2 reads (spec) | S5 write (model) | S5 write (spec) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for c, o in zip(tr.cycles, outs):
        ins = ("rst_n = 0, " if not c.rst_n else "") + ("trigger" if c.trig else "idle")
        slot = f"PC {o.slot.pc} {o.slot.kind}" if o.slot else "–"
        mr = "; ".join(f"PC {r.pc} {x} = {dec(lane0(v))}" for r in o.operand_reads if r.stage == "S2"
                       for x, v in zip(r.operands, r.values)) or "–"
        sr = "; ".join([f"PC {p} {e} = {dec(b)}" for p, e, b in c.reads]
                       + [f"PC {p} EVEN_BANK = {dec(b)}" for p, b in c.bank_data]) or "–"
        w = o.rf_write if o.rf_write is not None and o.rf_write.source == "S5" else None
        mw = (f"{w.file}[{w.idx}] ← {dec(lane0(w.data))}" if w else
              f"col {o.bank_wr.col} ← {dec(lane0(o.bank_wr.data))}" if o.bank_wr else "–")
        sw = f"PC {c.write[0]}: {c.write[1]} ← {dec(c.write[2])}" if c.write else "–"
        print(f"| {c.cycle} | {cyc[c.cycle]} | {ins} | {slot} | {stage_cells(o)} | {mr} | {sr} | {mw} | {sw} |")
    print()
    print(f"Rule-break reports: {[(r.rule, r.cycle, r.detail) for r in h.reports] or 'none'}.")
    print()


def toy_exit_g(fault=False):
    """test_exit_loop_cleared, case G, step by step; with the fault, where
    it fails."""
    if fault:
        import model_core
        import inspect
        src = inspect.getsource(model_core)
        exec(compile(src.replace("        nxt.update(pc=0, loop_active=0, loop_cnt=0)", "        nxt.update(pc=0)"),
                     model_core.__file__, "exec"), model_core.__dict__)
    h = Harness()
    h.program(asm.assemble("\n".join(tmc.KERNEL1)).words)
    for s in (0, 1):
        for c in range(8):
            h.bank.preload(s, 0, c, pack([c + 16 * s] * 16))
    rows = []

    def trig(step):
        o = h.step(trig_valid=1, trig_row=0, trig_col=0)
        x = o.slot
        rows.append((step, "trigger", f"PC {x.pc} {x.kind}" + (f" (JUMP at PC {x.jump_pc})" if x.jump_pc is not None else ""),
                     f"active {x.loop_active}" + (f", cnt {x.loop_cnt}" if x.loop_active else ""), o.busy))

    def write(what, pc, text):
        o = h.step(cfg_wr_en=1, cfg_wr_sel=7, cfg_wr_idx=pc, cfg_wr_data=asm.assemble(text, allow=asm.WAIVABLE).words[0])
        took = o.rf_write is not None and o.rf_write.source == "cfg"
        rows.append(("–", f"CRF[{pc}] ← `{text}`", "takes effect" if took else "ignored, TOP-IF-6 report", "", o.busy))
        return took

    def idle(n):
        bs = [h.step().busy for _ in range(n)]
        rows.append(("–", f"{n} idle cycles", "", "", " ".join(map(str, bs))))

    trig(1)
    trig(2)
    idle(5)
    write("", 1, "EXIT")
    write("", 2, "JUMP -2, 1")
    trig(3)
    trig(4)
    idle(5)
    loaded = [write("", i, t) for i, t in enumerate(tmc.KERNEL2)]
    if all(loaded):
        for s in range(5, 9):
            trig(s)
    print("| Step | Host | Slot issued | Loop state after | busy |")
    print("|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(str(x) for x in r) + " |")
    print()


def toy_reset_sweep():
    """test_hazard_reset_count's grid for the register pair."""
    print("| k | reset | report | consumer reads | consumer writes |")
    print("|---|---|---|---|---|")
    for k in range(1, 5):
        for where in ["before", "between", 1, 2, 3, 4]:
            h, p, q, r = tmh._pair_run("register", k, where)
            rd = [x for o in h.outs for x in o.operand_reads if x.stage == "S2" and x.slot_cycle == q][0]
            wrote = [o for o in h.outs if o.rf_write is not None and o.rf_write.source == "S5"
                     and (o.rf_write.file, o.rf_write.idx) == ("GRF_A", 7)]
            w = f"{where} cycle(s) after C" if isinstance(where, int) else f"{where} the slots"
            rep = ", ".join(f"{a} in C's slot cycle" if c == q else f"{a} at {c}" for a, c in rule_reports(h)) or "–"
            print(f"| {k} | {w} | {rep} | {dec(lane0(rd.values[0]))} | {'yes' if wrote else 'no (removed)'} |")
    print()


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "A"):
        print("### Case A\n")
        toy_trace("A")
    if which in ("all", "B"):
        print("### Case B\n")
        toy_trace("B")
    if which in ("all", "G"):
        print("### Case G\n")
        toy_exit_g()
    if which in ("all", "reset"):
        print("### Reset sweep, register pair\n")
        toy_reset_sweep()
    if which == "G-fault":
        print("### Case G with exit_keeps_loop\n")
        toy_exit_g(fault=True)
