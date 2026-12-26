"""Worked examples for model.md: the model's code on two small cases.

Owner: DV. Prints, from the merged spec and the code at this commit:
1. test_unfused_witness's MAD, cycle by cycle through the harness, then the
   model's S3 and S4 values next to the oracle's two float16 steps, and the
   check;
2. test_control_jump_broken's case 9, the model's slot trace next to the
   bankside columns of the guide's table.

    .venv/bin/python src/top/dv/doc/model_toy.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "env"), str(HERE.parent / "unit"),
                str(HERE.parents[2] / "common" / "dv" / "env")]

import numpy as np            # noqa: E402

import asm                    # noqa: E402
import model_core as mc       # noqa: E402
import np_oracle as npo       # noqa: E402
import model_spec_cases as msc  # noqa: E402
import spec_cases             # noqa: E402
from model_util import Bench, pack, unpack  # noqa: E402


def h(x):
    return f"0x{int(x):04X}"


def witness():
    text = "MAD GRF_A[0], GRF_A[1], GRF_B[1], SRF_A[1]\nEXIT\n"
    print("Program (assembled with every rule check on):\n")
    print("```")
    for w, line in zip(asm.assemble(text).words, text.splitlines()):
        print(f"0x{w:08X}  {line}")
    print("```\n")
    a = [0x3C02] * 16
    b = Bench(text)
    b.load("GRF_A", 1, pack(a))
    b.load("GRF_B", 1, pack(a))
    b.load("SRF_A", 1, 0xBC00)
    b.run([(0, 0), (0, 0)])
    got = b.read("GRF_A", 0)
    print("Every cycle the harness drove (`h.outs`), from the reset on:\n")
    print("| Cycle | Inputs | Slot issued | Write at the end of the cycle | busy | err_illegal | dbg_rd_data lane 0 |")
    print("|---|---|---|---|---|---|---|")
    inputs = ["rst_n = 0", "cfg CRF[0]", "cfg CRF[1]", "cfg GRF_A[1]", "cfg GRF_B[1]", "cfg SRF_A[1]",
              "trigger", "trigger", "idle", "idle", "idle", "idle", "idle", "debug read GRF_A[0]"]
    for t, o in enumerate(b.h.outs):
        slot = "–" if o.slot is None else f"PC {o.slot.pc} {o.slot.kind}"
        wr = "–"
        if o.rf_write is not None:
            d = o.rf_write.data
            v = h(d & 0xFFFF) if o.rf_write.file != "CRF" else f"0x{d:08X}"
            wr = f"{o.rf_write.file}[{o.rf_write.idx}] ← {v} ({o.rf_write.source})"
        dbg = "–" if not o.defined or t != len(b.h.outs) - 1 else h(o.dbg_rd_data & 0xFFFF)
        busy = "–" if o.busy is None else o.busy
        err = "–" if o.err_illegal is None else o.err_illegal
        print(f"| {t} | {inputs[t] if t < len(inputs) else 'idle'} | {slot} | {wr} | {busy} | {err} | {dbg} |")
    print()
    op = mc.decode_op(asm.assemble(text).words[0])
    rf = mc.RegFiles()
    rf.set("GRF_A", 1, pack(a))
    rf.set("GRF_B", 1, pack(a))
    rf.set("SRF_A", 1, 0xBC00)
    vals, _ = mc.read_sources(op, rf, None)
    prod = mc.mult_stage(op, vals)
    s4 = mc.add_stage(op, vals, prod)
    with np.errstate(all="ignore"):
        p16 = npo.h([0x3C02]) * npo.h([0x3C02])
    print("Lane 0, the model's stages (`model_core`) and the oracle's steps (`np_oracle.mad`):\n")
    print("| Step | Model | Oracle (NumPy float16) |")
    print("|---|---|---|")
    print(f"| S2: sources | {h(vals[0][0])}, {h(vals[1][0])}, SRF_A[1] = {h(vals[2])} (broadcast) | "
          f"a = b = 0x3C02 (1 + 2^-9), c = 0xBC00 (-1) |")
    print(f"| S3: round(a × b) | {h(prod[0])} | `a * b` = {h(npo.bits(p16)[0])} (1 + 2^-8; exact 1 + 2^-8 + 2^-18) |")
    print(f"| S4: round(product + c) | {h(s4[0])} | `p + c` = {h(npo.mad([0x3C02], [0x3C02], [0xBC00])[0])} (2^-8) |")
    fused = np.float16(np.float64(npo.h([0x3C02])[0]) ** 2 - 1.0)
    print(f"| fused, for contrast | – | {h(np.array([fused]).view(np.uint16)[0])} |")
    print()
    want = npo.mad(np.array(a, np.uint16), np.array(a, np.uint16), np.full(16, 0xBC00, np.uint16))
    ok = (unpack(got) == want).all()
    print(f"The check: `unpack(read GRF_A[0]) == npo.mad(a, b, c)` on all 16 lanes: "
          f"{'pass' if ok else 'FAIL'} (lane 0 {h(unpack(got)[0])}). Reports: {b.reports or 'none'}.")
    print()


def case9():
    prog = spec_cases.jump_cases()[9]
    rows = msc.jump_case_tables()[9]
    b = Bench(prog, allow=asm.WAIVABLE)
    for c in range(32):
        b.bank("EVEN_BANK", 0, c, pack([c] * 16))
    outs = b.run([(0, k) for k in range(len(rows))], drain=False)
    outs.append(b.h.step())
    print("```\n" + prog + "```\n")
    print("| Slot | Guide: issued | Model: kind, PC | JUMP resolved | Guide: err after | Model | "
          "Guide: loop after | Model |")
    print("|---|---|---|---|---|---|---|---|")
    for k, ((slot, kind, pc, err, act, cnt), x) in enumerate(zip(rows, b.h.slots())):
        mpc = x.hold_pc if x.kind == "HOLD" else x.pc
        g_loop = f"active {act}" + (f", cnt {cnt}" if cnt is not None else "")
        m_loop = f"active {x.loop_active}" + (f", cnt {x.loop_cnt}" if x.loop_active else "")
        jp = "–" if x.jump_pc is None else f"PC {x.jump_pc}"
        print(f"| {slot} | {kind} {pc} | {x.kind} {mpc} | {jp} | {err} | {outs[k + 1].err_illegal} | "
              f"{g_loop} | {m_loop} |")
    print()


if __name__ == "__main__":
    print("## Toy 1: test_unfused_witness, the MAD\n")
    witness()
    print("## Toy 2: test_control_jump_broken, case 9\n")
    case9()
