"""The NaN cases of #165 run on ANEMOS's pim-cores twice: as built (unchanged
sources) and with the SRF's feedback loop cut, to confirm the explanation in
the theory of operation ("ANEMOS's model and NaNs", [TOP-FP-6]).

The explanation (read from ANEMOS commit f2d4018, shown on ANEMOS's own SRF
by anemos_srf_nan.cpp): `imc_core.h` binds the SRF's read port `srf_out` back
to the SRF's own `srf_in`, and `srf::comb_method` (src/srf.cpp) is sensitive
to `srf_in` and writes the read port. Under SystemC's sc_signal a write is a
change when !(new == current), and half's operator== is false for a NaN. So a
NaN on the read port is rewritten in endless delta cycles, and simulation
time stops. The read port shows SRF_M[0] whenever no instruction reads the
SRF (the decoder's idle index 0 and select SRF_M, src/instr_decoder.cpp).

The patched build changes one thing in a scratch copy of the sources:
srf::comb_method writes the read port only when the selected value's bits
differ from the port's (a NaN rewritten with the same bits is then no
change). If the explanation is right, every SRF case below finishes on the
patched build, and the cases with no NaN on the SRF port are unaffected. The
patched build is a test instrument only; nothing in bankside depends on it.

The kernels are DV's VER-2 kernel builder and runner (src/top/dv/env,
src/top/dv/unit/anemos_kernels.py, #119), used as a library: each kernel
has every register entry loaded with finite values, then the entries named.

Run from the repo root, after src/top/dv/anemos/fetch_build.sh (needs
SystemC, as that build does; about 1 minute: each run without a result
waits 5 s):

    .venv/bin/python src/top/doc/examples/anemos_srf_nan_runs.py <scratch dir> > src/top/doc/examples/anemos_srf_nan_runs.out

Exits non-zero if a case's outcome on either build is not the one listed.
"""
import random
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for p in ("src/top/dv/env", "src/common/dv/env", "src/top/dv/unit"):
    sys.path.insert(0, str(ROOT / p))

import anemos_runner as ar      # noqa: E402
import anemos_translate as at   # noqa: E402
from anemos_kernels import mk   # noqa: E402

ANEMOS = ar.ANEMOS_DIR / "sim" / "cnm_framework"
NAN, NNAN, SNAN_NEG, INF = 0x7E00, 0xFE00, 0xFE01, 0x7C00
TIMEOUT = 5.0

OLD = """    if (rd_a_nm) {
        rd_port->write(rd_port_a);
    } else {
        rd_port->write(rd_port_m);
    }"""
NEW = """    {   // #165 test patch: write the read port only when its bits change
        cnm_t v = rd_a_nm ? rd_port_a.read() : rd_port_m.read();
        cnm_t c = rd_port->read();
        if (std::memcmp(&v, &c, sizeof v) != 0)
            rd_port->write(v);
    }"""

ST = ["MOV EVEN_BANK, GRF_A[2]", "EXIT"]          # store GRF_A[2] and stop
G = lambda v: [v] * 16                            # noqa: E731

# (name, program, register entries, outcome as built, outcome patched); outcome: "hang" or "ends"
CASES = [
    ("SRF_M[0] = 0x7E00, never read", ["MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("SRF_M", 0): NAN}, "hang", "ends"),
    ("SRF_M[0] = 0xFE00, never read", ["MOV EVEN_BANK, GRF_A[0]", "EXIT"], {("SRF_M", 0): NNAN}, "hang", "ends"),
    ("MOV SRF_M[0], GRF_A[1] (lane 0 a NaN), never read", ["MOV SRF_M[0], GRF_A[1]"] + ST,
     {("GRF_A", 1): G(NAN)}, "hang", "ends"),
    ("MOV GRF_A[2], SRF_M[3], SRF_M[3] a NaN", ["MOV GRF_A[2], SRF_M[3]"] + ST, {("SRF_M", 3): NAN}, "hang", "ends"),
    ("MOV GRF_A[2], SRF_A[3], SRF_A[3] a NaN", ["MOV GRF_A[2], SRF_A[3]"] + ST, {("SRF_A", 3): NAN}, "hang", "ends"),
    ("MOV GRF_A[2], SRF_A[0], SRF_A[0] a NaN", ["MOV GRF_A[2], SRF_A[0]"] + ST, {("SRF_A", 0): NAN}, "hang", "ends"),
    ("MOV SRF_A[1], SRF_M[3], SRF_M[3] a NaN", ["MOV SRF_A[1], SRF_M[3]"] + ST, {("SRF_M", 3): NAN}, "hang", "ends"),
    ("MOV(RELU) GRF_A[2], SRF_M[3], SRF_M[3] = 0xFE01", ["MOV(RELU) GRF_A[2], SRF_M[3]"] + ST,
     {("SRF_M", 3): SNAN_NEG}, "hang", "ends"),
    ("ADD GRF_A[2], GRF_A[1], SRF_A[3], SRF_A[3] a NaN (D4's row)", ["ADD GRF_A[2], GRF_A[1], SRF_A[3]", "NOP 3"] + ST,
     {("SRF_A", 3): NAN}, "hang", "ends"),
    ("SRF_M[3] = NaN, never read", ST, {("SRF_M", 3): NAN}, "ends", "ends"),
    ("SRF_A[0] = NaN, never read", ST, {("SRF_A", 0): NAN}, "ends", "ends"),
    ("MOV SRF_A[0], GRF_A[1] (lane 0 a NaN), never read", ["MOV SRF_A[0], GRF_A[1]"] + ST,
     {("GRF_A", 1): G(NAN)}, "ends", "ends"),
    ("MOV SRF_M[1], GRF_A[1] (lane 0 a NaN), never read", ["MOV SRF_M[1], GRF_A[1]"] + ST,
     {("GRF_A", 1): G(NAN)}, "ends", "ends"),
    ("SRF_M[0] = +Inf, never read", ST, {("SRF_M", 0): INF}, "ends", "ends"),
    ("control, no SRF: MUL GRF_A[2], GRF_A[1], GRF_B[1], GRF_A[1] a NaN (D4's row)",
     ["MUL GRF_A[2], GRF_A[1], GRF_B[1]", "NOP 3"] + ST, {("GRF_A", 1): G(NAN)}, "hang", "hang"),
]


def build_patched(scratch: Path) -> Path:
    src = scratch / "cnm_patched"
    build = scratch / "build_patched"
    if src.exists():
        shutil.rmtree(src)
    shutil.copytree(ANEMOS / "src", src / "src")
    f = src / "src" / "srf.cpp"
    text = f.read_text()
    assert text.count(OLD) == 1, "srf.cpp is not the f2d4018 text this patch expects"
    f.write_text(text.replace('#include "srf.h"', '#include "srf.h"\n#include <cstring>').replace(OLD, NEW))
    build.mkdir(parents=True, exist_ok=True)
    subprocess.run(["make", "--no-print-directory", "-s", "-f", str(ar.ANEMOS_DIR / "anemos.mk"), "-C", str(build),
                    f"-j{max(1, (__import__('os').cpu_count() or 1))}", f"ANEMOS={src}", f"HERE={ar.ANEMOS_DIR}",
                    "pim-cores", "layout"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return build


def run(n, lines, regs, build):
    ar.BUILD = build
    k = mk(f"srfnan{n}", lines, random.Random(165), regs)
    tr = at.translate(k, random.Random(165))
    if not tr.ok:
        return "not translated", "; ".join(r.key for r in tr.reasons)
    res = ar.run(tr, timeout=TIMEOUT)
    if res.status == "ok":
        w = res.writes[-1]
        return "ends", f"{len(res.writes)} store(s); last lanes 0..3: " + " ".join(f"{x:04X}" for x in w.lanes[:4])
    if "didn't finish" in res.message:
        return "hang", f"no result in {TIMEOUT:g} s"
    return "error", res.message.splitlines()[0]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ok, why = ar.available()
    if not ok:
        sys.exit(why)
    stock = ar.BUILD
    patched = build_patched(Path(sys.argv[1]).resolve())
    print(f"ANEMOS {ANEMOS.name} at f2d4018; patch: srf::comb_method writes rd_port only when its bits change")
    print(f"time limit {TIMEOUT:g} s per run; 'hang' = pim-cores didn't finish, 'ends' = it finished\n")
    bad = 0
    for n, (name, lines, regs, want_stock, want_patched) in enumerate(CASES):
        print(name)
        print("    " + "; ".join(lines))
        for label, build, want in (("as built", stock, want_stock), ("patched ", patched, want_patched)):
            got, detail = run(n, lines, regs, build)
            mark = "agree" if got == want else "DIFFER"
            bad += got != want
            print(f"    {label}: {got:5} ({detail})  [{mark}: expected {want}]")
    print(f"\n{len(CASES)} cases, {bad} differ from the expected outcome")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
