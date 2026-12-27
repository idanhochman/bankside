"""The toy example of vs_anemos.md: one small kernel through the VER-2
comparison of #119, step by step. Owner: DV.

A ReLU of a bank column, an ADD and two stores, with lanes chosen so that
one is marked (a negative NaN into the ReLU), one compares as a NaN class,
one as -0 against +0, and the rest are plain numbers. It runs on the model
(compare.run_model) and on ANEMOS (anemos_runner, the local build), and
prints every step. ANEMOS's run is left in
src/top/dv/anemos/sim/run/kernels/vs_toy/ (pch_wave.fst for the page's
figure).

    .venv/bin/python src/top/dv/doc/vs_anemos_toy.py
"""
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent / "env", HERE.parent / "unit", HERE.parents[2] / "common" / "dv" / "env"):
    sys.path.insert(0, str(p))

import anemos_runner as ar     # noqa: E402
import anemos_stream as ast    # noqa: E402
import anemos_translate as at  # noqa: E402
import asm                     # noqa: E402
import compare as cp           # noqa: E402
import fp16_lane as fp         # noqa: E402
from anemos_util import kernel, regs_all  # noqa: E402

LINES = ["MOV(RELU) GRF_A[0], EVEN_BANK",       # ReLU of the column
         "NOP 1",
         "ADD GRF_B[0], GRF_A[0], GRF_A[1]",    # + GRF_A[1]
         "NOP 1",
         "MOV ODD_BANK, GRF_B[0]",              # write 0: the sum
         "MOV EVEN_BANK, GRF_A[1]",             # write 1: GRF_A[1] as loaded
         "EXIT"]
COLUMN = [0xFE00, 0xBC00, 0x7C01, 0x3C00] + [0x3C00] * 12     # -NaN, -1, +sNaN, 1, 1...
GRF_A1 = [0x4000, 0x4000, 0x3C00, 0x8000] + [0x3800] * 12     # 2, 2, 1, -0, 0.5...
SHOW = 5


def h4(v):
    return f"0x{v:04X}"


def lanes(v, n=SHOW):
    return " ".join(h4(x) for x in v[:n])


def main():
    regs = regs_all(random.Random(1))
    regs[("GRF_A", 1)] = GRF_A1
    addrs = [(100, 7), (0, 0), (0, 1), (0, 2), (33, 3), (44, 4), (0, 5)]
    k = kernel("vs_toy", LINES, regs=regs, bank={(0, 100, 7): COLUMN}, addresses=addrs)
    tr = at.translate(k, random.Random(1))
    assert tr.ok, [str(r) for r in tr.reasons]

    print("1. The kernel (ANEMOS's layout, the probes' encoder) and its data, lanes 0 to 4\n")
    for pc, (w, l) in enumerate(zip(k.words, LINES)):
        print(f"   PC {pc}  0x{w:08X}  {l}")
    print(f"\n   EVEN_BANK row 100 col 7: {lanes(COLUMN)} ...")
    print(f"   GRF_A[1]:                {lanes(GRF_A1)} ...")

    print("\n2. Translated: no exclusion; NOPs inserted for [TOP-HAZ-3]\n")
    for pc, w in enumerate(tr.words):
        o = tr.orig[pc]
        print(f"   PC {pc}  0x{w:08X}  {asm.disasm(w, pc)[0]:36s} " + ("inserted" if o is None else f"kernel PC {o}"))

    print("\n3. The model, masks on (compare.run_model): each write with its lane marks\n")
    h = cp.run_model(tr)
    for o in h.outs:
        w = o.rf_write
        if w is not None and w.source == "S5":
            v = fp.lanes(w.data)
            print(f"   S5 write {w.file}[{w.idx}]: {lanes(v)} ...  marks 0x{w.mask:04X}")
        if o.bank_wr is not None:
            b = o.bank_wr
            print(f"   S5 store bank {b.sel} row {b.row} col {b.col}: {lanes(fp.lanes(b.data))} ...  marks 0x{b.mask:04X}")
    print(f"   reports: {h.reports or 'none'}")

    print("\n4. ANEMOS (anemos_runner.run, the local build)\n")
    res = ar.run(tr, nan_check=lambda t: cp.nan_check(t, h))
    for w in res.writes:
        print(f"   store bank {w.bank} row {w.row} col {w.col}: {lanes(w.lanes)} ...  (cycle {w.cycle})")

    print("\n5. The comparison, lane by lane (compare.compare)\n")
    mw = h.bank_writes()
    print("   write lane  model   ANEMOS  verdict")
    for n, (m, a) in enumerate(zip(mw, res.writes)):
        ml = [int(x) for x in fp.lanes(m.data)]
        for l in range(SHOW):
            x, y = ml[l], a.lanes[l]
            if m.mask >> l & 1:
                why = "marked: skipped, counted" + (" (they differ)" if not cp.same_lane(x, y) else "")
            elif x == y:
                why = "equal"
            elif cp.same_lane(x, y):
                why = "equal as NaNs ([TOP-FP-6])" if cp.is_nan(x) else "equal as zeros (0x8000 against 0x0000)"
            else:
                why = "MISMATCH"
            print(f"   {n:5d} {l:4d}  {h4(x)}  {h4(y)}  {why}")
        rest = all(cp.same_lane(ml[l], a.lanes[l]) for l in range(SHOW, 16))
        print(f"   {n:5d}  5-15 {'equal' if rest else 'MISMATCH'}")
    c = cp.compare(mw, res.writes)
    print(f"\n   {c.writes} writes, {c.lanes} lanes: {c.masked_lanes} marked ({c.masked_differ} differ), "
          f"{c.nan_lanes} NaN class, {c.zero_sign_lanes} zero sign; mismatches: {c.mismatches or 'none'}")
    print(f"   -> {'agree' if c.ok else 'differ'}")
    print(f"\n   ANEMOS's run: {res.folder.relative_to(HERE.parents[3])}")


if __name__ == "__main__":
    main()
