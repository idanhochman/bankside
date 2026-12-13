#!/usr/bin/env python3
"""Runs a NOP/EXIT kernel on the local ANEMOS build and checks that ANEMOS
executed it. The smoke run of fetch_build.sh; see src/top/dv/doc/anemos_build.md.

The kernel is two CRF entries, NOP 1 and EXIT, written by the host and then
triggered by four PIM commands, one per cycle. The words come from the
programmer's guide (src/top/doc/programmers_guide.md: the control format is
the same in ANEMOS and bankside; NOP is opcode 0 with IMM0 the length, EXIT
opcode 2). The command file (.sci0) is ANEMOS's own input format for its
pseudo-channel simulator pim-cores, built with the address fields that DV's
layout probe prints from ANEMOS's headers.

ANEMOS writes a VCD (pch_wave.vcd). The check reads it at each rising clock
edge, with the values just before the edge, and requires:
  1. the two CRF writes, to entries 0 and 1;
  2. at the four PIM commands, the decoder sees (PC, word) =
     (0, NOP 1), (1, EXIT), (0, NOP 1), (1, EXIT): the kernel ran, EXIT sent
     the PC back to 0, and the second trigger reran it;
  3. no bank write (ANEMOS's results file is empty).

--break stimulus writes NOP 1 into CRF[1] instead of EXIT; --break expected
checks against a wrong sequence. Both must FAIL: they show the check can fail.
Only the Python standard library is used. If GTKWave's vcd2fst is on the
PATH, the VCD is also converted to pch_wave.fst, for the review page's image.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "nop_exit"

# From the programmer's guide, "Opcodes and operand codes" and "ANEMOS's
# layout" (control format: OPCODE 31-28, IMM0 18-11, IMM1 10-0).
NOP_1 = (0 << 28) | (1 << 11)     # NOP 1  = 0x00000800
EXIT = (2 << 28)                  # EXIT   = 0x20000000


def layout(build: Path) -> dict:
    out = subprocess.run([str(build / "layout")], check=True, capture_output=True, text=True,
                         env={**os.environ, "SYSTEMC_DISABLE_COPYRIGHT_MESSAGE": "1"}).stdout
    return {k: int(v) for k, v in (line.split() for line in out.splitlines() if line.strip())}


def check_words(L: dict) -> list[str]:
    """The guide's words against ANEMOS's opcodes.h: a mismatch is a finding."""
    errs = []
    anemos_nop = (L["OP_NOP"] << L["OPCODE_END"]) | (1 << L["IMM0_END"])
    anemos_exit = L["OP_EXIT"] << L["OPCODE_END"]
    if anemos_nop != NOP_1:
        errs.append(f"NOP 1: guide 0x{NOP_1:08X}, ANEMOS opcodes.h 0x{anemos_nop:08X}")
    if anemos_exit != EXIT:
        errs.append(f"EXIT: guide 0x{EXIT:08X}, ANEMOS opcodes.h 0x{anemos_exit:08X}")
    return errs


def sci0(L: dict, crf: list[int], triggers: int) -> str:
    """ANEMOS's command file: 'cycle address command [data...]' per line.
    Row MSB = 1 selects a register-file write, the rest of the row the file
    (RF_CRF), the column the entry; row MSB = 0 is a PIM command."""
    lines, cycle = [], 1
    for idx, word in enumerate(crf):
        addr = (1 << L["RO_STA"]) | (L["RF_CRF"] << L["RO_END"]) | (idx << L["CO_END"])
        lines.append(f"{cycle} 0x{addr:x} WR 0x{word:x}")
        cycle += 1
    for _ in range(triggers):
        lines.append(f"{cycle} 0x0 RD")     # bank 0, row 0, column 0
        cycle += 1
    return "\n".join(lines) + "\n"


def read_vcd(path: Path, names: list[str]) -> list[dict]:
    """Rows of {name: value} at each rising edge of clk, values just before it."""
    ids, cur, rows = {}, {}, []
    want = set(names) | {"clk"}
    with open(path) as f:
        it = iter(f)
        for line in it:
            tok = line.split()
            if tok[:1] == ["$var"] and tok[4] in want:
                ids.setdefault(tok[3], tok[4])
            if tok[:1] == ["$enddefinitions"]:
                break
        missing = want - set(ids.values())
        if missing:
            raise SystemExit(f"FAIL: the VCD has no {sorted(missing)}")
        t, pending = 0, {}

        def settle():
            # Apply the changes of time t; record a row on a clk 0 -> 1 edge,
            # with the values from before t.
            if pending.get("clk") == 1 and cur.get("clk") == 0:
                rows.append({"time": t, **{n: cur.get(n) for n in names}})
            cur.update(pending)
            pending.clear()

        for line in it:
            line = line.strip()
            if not line or line.startswith("$"):
                continue
            if line[0] == "#":
                settle()
                t = int(line[1:])
            elif line[0] in "bB":
                val, vid = line[1:].split()
                if vid in ids:
                    pending[ids[vid]] = int(val, 2) if set(val) <= {"0", "1"} else None
            elif line[0] in "01xXzZ" and line[1:] in ids:
                pending[ids[line[1:]]] = int(line[0]) if line[0] in "01" else None
        settle()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build", type=Path, default=HERE / "sim" / "build",
                    help="the folder with pim-cores and layout (default: %(default)s)")
    ap.add_argument("--break", dest="brk", choices=["stimulus", "expected"],
                    help="break the kernel or the expected values on purpose: the check must FAIL")
    a = ap.parse_args()

    L = layout(a.build)
    errs = check_words(L)
    if errs:
        print("FAIL: the guide's control words don't match ANEMOS's opcodes.h:\n  " + "\n  ".join(errs))
        return 1

    crf = [NOP_1, NOP_1 if a.brk == "stimulus" else EXIT]
    expect = [(0, NOP_1), (1, EXIT), (0, NOP_1), (1, EXIT)]
    if a.brk == "expected":
        expect[2] = (2, 0)
    run = a.build.parent / "run" / NAME
    (run / "inputs" / "SystemC").mkdir(parents=True, exist_ok=True)
    (run / "inputs" / "results").mkdir(parents=True, exist_ok=True)
    stream = sci0(L, crf, len(expect))
    (run / "inputs" / "SystemC" / f"{NAME}.sci0").write_text(stream)
    for stale in (run / "pch_wave.vcd", run / "pch_wave.fst", run / "inputs" / "results" / f"{NAME}.results"):
        stale.unlink(missing_ok=True)

    print(f"kernel: CRF[0] = 0x{crf[0]:08X}, CRF[1] = 0x{crf[1]:08X}"
          + (f"   (broken on purpose: --break {a.brk})" if a.brk else ""))
    print(f"command file {run / 'inputs/SystemC' / (NAME + '.sci0')}:")
    print("".join("  " + s + "\n" for s in stream.splitlines()), end="")
    sim = subprocess.run([str(a.build / "pim-cores"), NAME], cwd=run, capture_output=True, text=True,
                         env={**os.environ, "SYSTEMC_DISABLE_COPYRIGHT_MESSAGE": "1"})
    print("pim-cores: " + (sim.stdout + sim.stderr).strip().replace("\n", "\n  "))
    if sim.returncode != 0:
        print(f"FAIL: pim-cores exited with {sim.returncode}")
        return 1

    names = ["RD", "WR", "crf_wr_en", "crf_wr_addr", "PC", "instr"]
    rows = read_vcd(run / "pch_wave.vcd", names)
    period = L["CLK_PERIOD"]
    print(f"\nvalues just before each rising edge of clk ({period} ps), from {run / 'pch_wave.vcd'}:")
    print(f"{'cycle':>5} {'time(ps)':>9} {'RD':>3} {'WR':>3} {'crf_wr_en':>9} {'crf_wr_addr':>11} {'PC':>3} {'instr':>10}")
    fmt = lambda v, w=0: "x" if v is None else (f"0x{v:08X}" if w else str(v))
    for i, r in enumerate(rows):
        print(f"{i:>5} {r['time']:>9} {fmt(r['RD']):>3} {fmt(r['WR']):>3} {fmt(r['crf_wr_en']):>9} "
              f"{fmt(r['crf_wr_addr']):>11} {fmt(r['PC']):>3} {fmt(r['instr'], 1):>10}")

    fails = []
    writes = [r["crf_wr_addr"] for r in rows if r["crf_wr_en"] == 1]
    if writes != [0, 1]:
        fails.append(f"CRF writes to entries {writes}, expected [0, 1]")
    seen = [(r["PC"], r["instr"]) for r in rows if r["RD"] == 1]
    if seen != expect:
        show = lambda s: ", ".join(f"({p}, {fmt(w, 1)})" for p, w in s)
        fails.append(f"(PC, word) at the PIM commands: {show(seen)}; expected {show(expect)}")
    results = (run / "inputs" / "results" / f"{NAME}.results").read_text()
    if results.strip():
        fails.append(f"bank writes in the results file, expected none:\n{results}")

    # The review page's image is drawn from an FST (the waves tool reads FST
    # only); GTKWave's vcd2fst converts ANEMOS's VCD when it is installed.
    if shutil.which("vcd2fst"):
        subprocess.run(["vcd2fst", "pch_wave.vcd", "pch_wave.fst"], cwd=run, check=True, capture_output=True)
        print(f"\nwrote {run / 'pch_wave.fst'} (for the review page's image)")

    print()
    for f in fails:
        print(f"FAIL: {f}")
    if fails:
        return 1
    print("PASS: ANEMOS loaded NOP 1 and EXIT into CRF[0..1] and ran them twice: "
          "(0, NOP 1), (1, EXIT), (0, NOP 1), (1, EXIT); no bank writes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
