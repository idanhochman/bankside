"""The toy example of anemos_translate.md: one small ANEMOS kernel through the
translator, the two streams and the runner, step by step; then two kernels
that are excluded, with the report.

Owner: DV. From the repo root:

    .venv/bin/python src/top/dv/doc/anemos_toy.py            # needs ANEMOS for part 5 (skipped without it)

Everything printed comes from the code under test (env/anemos_*.py); the
script only shows it.
"""
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent / "env", HERE.parents[3] / "src" / "common" / "dv" / "env", HERE.parent / "unit"):
    sys.path.insert(0, str(p))

import asm                       # noqa: E402
import isa                       # noqa: E402
import anemos_runner as ar       # noqa: E402
import anemos_stream as ast      # noqa: E402
import anemos_translate as at    # noqa: E402
from anemos_util import kernel   # noqa: E402

LINES = ["MOV GRF_A[0], EVEN_BANK", "NOP 1", "ADD GRF_A[1], GRF_A[0], GRF_A[0]", "NOP 1",
         "MOV EVEN_BANK, GRF_A[1]", "NOP 3", "JUMP -6, 2", "EXIT"]
A, Z = (100, 7), (0, 0)
ADDRS = [A, Z, A, Z, A, Z, Z, Z] * 3 + [Z]
COL = [0x3C00 + i for i in range(16)]


def h(ls):
    return f"16 x 0x{ls[0]:04X}" if len(set(ls)) == 1 else f"[0x{ls[0]:04X}, 0x{ls[1]:04X}, ... 0x{ls[15]:04X}]"


def main():
    k = kernel("toy", LINES, regs={}, addresses=ADDRS, bank={(0, 100, 7): COL})
    print("1. The kernel, in ANEMOS's layout (the probes' encoder), and each word translated\n")
    print("   PC  ANEMOS word  instruction                          bankside word")
    for pc, (line, aw) in enumerate(zip(LINES, k.words)):
        bw, rs = at.translate_word(aw)
        print(f"   {pc:2d}  0x{aw:08X}   {line:36s} 0x{bw:08X}" + (f"  {rs}" if rs else ""))
    tr = at.translate(k, random.Random(1))
    assert tr.ok, tr.reasons

    print("\n2. ANEMOS's run, one command per cycle, with the read and write cycles of the timing table\n")
    print("   cmd  PC  kind  reads (cycle file[i])               write lands")
    for s in tr.anemos:
        reads, wr = at.anemos_timing(tr.base_words[s.pc]) if s.kind == "exec" else ([], None)
        rd = ", ".join(f"{s.n + c} {f}[{i}]" for c, f, i, _ in reads) or "-"
        w = f"{s.n + wr[0]} {wr[1]}[{wr[2]}]" if wr else "-"
        print(f"   {s.n:3d}  {s.pc:2d}  {s.kind:4s}  {rd:36s}{w}")
    print("   -> no read port shared, no two writes in one cycle, no write out of order, every read after\n"
          "      the write it needs has landed, every column read 4 or more commands after a store to it:\n"
          "      no exclusion (tr.reasons = [])")

    print("\n3. NOP insertion: the first [TOP-HAZ-3] or [TOP-HAZ-6] break along bankside's run, fixed, again\n")
    pads = [0] * len(tr.base_words)
    while True:
        words, orig = at._build(tr.base_words, pads)
        v = at.bankside_violation(words, orig, tr.addresses)
        if v is None:
            print("   no break left")
            break
        print(f"   {v[2]}: word {v[0]} ({LINES[v[0]]}) reads {v[3]}: {v[1]} slot(s) short -> NOP in front of it")
        pads[v[0]] += v[1]
    print(f"   pads: {tr.pads}\n")
    print("   bankside program (JUMP recomputed: it lands on the same word, at the NOP in front of it if any)")
    for pc, w in enumerate(tr.words):
        o = tr.orig[pc]
        print(f"   PC {pc:2d}  0x{w:08X}  {asm.disasm(w, pc)[0]:34s} " + ("inserted" if o is None else f"kernel PC {o}"))
    print(f"   assembler's rule check on it: {[str(f) for f in asm.check_rules(tr.words)] or 'no finding'}")

    an, bs = ast.anemos_stream(tr), ast.bankside_stream(tr)
    print(f"\n4. The streams: ANEMOS {len(an.pim)} commands (one per JUMP fetch, one per NOP cycle), "
          f"bankside {len(bs.triggers)} triggers\n")
    print("   ANEMOS                                      | bankside")
    bt = iter(bs.triggers)
    for c in an.pim:
        left = f"{c.cycle:3d} {'WR' if c.store else 'RD'} bank {c.bank} ({c.row:3d},{c.col:2d}) PC {c.step.pc} {c.step.kind:4s}"
        left += " +load" if c.load else "      "
        right = ""
        if c.step.kind != "jump":
            t = next(bt)
            while t.orig is None:
                right += f"(inserted NOP slot at ({t.row},{t.col}), PC {t.pc}) "
                t = next(bt)
            right += f"PC {t.pc} ({t.row},{t.col})"
        print(f"   {left:44s}| {right}")
    print(f"   host writes before the run: ANEMOS {[(x.cycle, x.file, x.idx) for x in an.host]}")

    print("\n5. The runner on ANEMOS\n")
    ok, why = ar.available()
    if not ok:
        print(f"   skipped: {why}")
    else:
        res = ar.run(tr)
        print(f"   status {res.status}, {res.runs} runs of pim-cores (the second and third with the stored columns)")
        for w in res.writes:
            print(f"   bank write: bank {w.bank} row {w.row} col {w.col} {h(w.lanes)} (cycle {w.cycle})")
        print(f"   the column started as {h(COL)}: x 2, x 4, x 8")
        print(f"   command file and VCD: {res.folder.relative_to(HERE.parents[3])}")

    print("\n6. Two kernels excluded, and the report\n")
    rep = at.Exclusions()
    rep.add_translation(tr)
    for name, lines in (("case_H", ["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "MOV GRF_A[0], SRF_M[1]", "EXIT"]),
                        ("fill", ["FILL GRF_A[0], EVEN_BANK", "MOV GRF_A[1], GRF_A[9]", "EXIT"])):
        rep.add_translation(at.translate(kernel(name, lines), random.Random(1)))
    print("   " + rep.text().replace("\n", "\n   "))


if __name__ == "__main__":
    main()
