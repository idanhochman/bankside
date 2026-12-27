"""Faults put into the lane masks, the comparison, the NaN verdict and the
tests' expected values on purpose, to show the tests of #119 catch them.

Owner: DV. Used by vs_anemos.md ("The checks can fail"). Each fault is one
edit of the source of masks.py, model.py, bank.py, compare.py,
anemos_stream.py or anemos_kernels.py, applied in memory to a pytest run
(the files on disk are never touched); the driver runs test_masks.py,
test_translate.py and test_vs_anemos.py once per fault, at seed 1, and
lists the tests that fail. The faults that only ANEMOS's runs can show are
caught only where ANEMOS is built (test_vs_anemos.py skips itself
elsewhere). The runs are one after another: the ANEMOS runs of two pytest
processes would share their folders.

    .venv/bin/python src/top/dv/doc/vs_anemos_faults.py                  # every fault, a table
    .venv/bin/python src/top/dv/doc/vs_anemos_faults.py no_broadcast     # one fault, pytest's output

As a pytest plugin (`-p vs_anemos_faults`, this folder on PYTHONPATH) it
applies the fault named by $VS_FAULT when the session starts, before any
test module imports the code.
"""
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
TESTS = ["src/top/dv/unit/test_masks.py", "src/top/dv/unit/test_translate.py",
         "src/top/dv/unit/test_vs_anemos.py"]

# name: (module, exact text, replacement, what it breaks)
FAULTS = {
    # --- where marks are set ---
    "relu_marks_neg_zero": ("masks", "RELU_GRF_LO, RELU_GRF_HI = 0xFC01, 0xFFFF",
                            "RELU_GRF_LO, RELU_GRF_HI = 0x8000, 0xFFFF",
                            "the ReLU row also marks 0x8000 to 0xFC00 (the -0 lane and every negative number)"),
    "relu_grf_by_sign": ("masks", "        return bits((x >= RELU_GRF_LO) & (x <= RELU_GRF_HI))",
                         "        return bits((x & fp.SIGN) != 0)",
                         "MOV(RELU) into a GRF marks by the sign bit, as into a bank"),
    "relu_srf_unmarked": ("masks", "        return int(int(v) & fp.SIGN != 0)", "        return 0",
                          "MOV(RELU) into an SRF marks nothing ([TOP-ISA-30] row lost)"),
    "relu_bank_unmarked": ("masks", "    return bits((x & fp.SIGN) != 0)                       # a bank",
                           "    return 0", "MOV(RELU) into a bank marks nothing ([TOP-ISA-30] row lost)"),
    # --- how marks travel ---
    "no_lanewise": ("masks", "    for s, m in zip(op.srcs, marks):                      # src0, src1, MAD's addend",
                    "    for s, m in []:", "ADD, MUL, MAD, MAC results ignore their operands' marks"),
    "no_broadcast": ("masks", "        return ALL if mark else 0", "        return mark",
                     "an SRF mark marks lane 0 only, not all 16 (no broadcast)"),
    "srf_any_lane": ("masks", "            mark = m if src.kind == \"srf\" else m & 1",
                     "            mark = m if src.kind == \"srf\" else int(m != 0)",
                     "GRF -> SRF takes a mark from any lane, not lane 0's"),
    "acc_unmarked": ("masks", "        mark |= acc_mark & ALL", "        pass",
                     "MAC's accumulator mark dropped"),
    "bank_forgets": ("bank", "            self.marks[(wr.sel, wr.row, wr.col)] = wr.mask\n", "",
                     "a bank store doesn't keep the marks with the column"),
    "no_clear": ("model", "                self.marks[(out.rf_write.file, out.rf_write.idx)] = out.rf_write.mask",
                 "                self.marks[(out.rf_write.file, out.rf_write.idx)] = out.rf_write.mask | "
                 "self.marks.get((out.rf_write.file, out.rf_write.idx), 0)",
                 "a write of an unmarked value doesn't clear the marks"),
    "marks_change_values": ("model", "        res = e.result\n",
                            "        res = e.result\n        if e.rmask:\n"
                            "            res = mc.Result(res.value & ~sum(0xFFFF << 16 * l for l in range(16) "
                            "if e.rmask >> l & 1), res.file, res.idx, res.bank_sel)\n",
                            "with masks on, a marked lane's value is zeroed at its write (the marks change a value)"),
    # --- the comparison ---
    "nan_bitwise": ("compare", "    if is_nan(a) and is_nan(b):\n        return True\n", "",
                    "NaNs compared bit for bit, not as a class"),
    "zero_signed": ("compare", "    return (a & 0x7FFF) == 0 and (b & 0x7FFF) == 0", "    return False",
                    "0x0000 and 0x8000 compared as different"),
    "mask_ignored": ("compare", "            if m.mask >> l & 1:", "            if False:",
                     "marked lanes compared like the others"),
    "mismatch_lost": ("compare", "            if not same_lane(x, y):\n                c.mismatches.append(",
                      "            if False:\n                c.mismatches.append(",
                      "an unmarked lane mismatch isn't recorded"),
    "count_unchecked": ("compare", "    if len(model_writes) != len(anemos_writes):", "    if False:",
                        "a missing bank write isn't a mismatch"),
    # --- the NaN verdict ---
    "nan_d4_only": ("compare", "                if op.name not in (\"MUL\", \"MAD\") and o.kind != \"srf\":",
                    "                if op.name not in (\"MUL\", \"MAD\") and o.name != \"SRF_A\" or "
                    "op.name == \"MOV\":",
                    "the NaN row as D4 had it: MUL, MAD, ADD's SRF_A only (no MOV from an SRF)"),
    "srfm0_ignored": ("compare", "            if is_nan(w.data):", "            if False:",
                      "SRF_M[0] holding a NaN not a NaN case"),
    "nan_marks_ignored": ("compare", "                if m and marked is None:", "                if False:",
                          "a marked lane into MUL, MAD or an SRF read not a NaN case"),
    "nan_always": ("compare", "    if marked:\n        return True, marked\n    return False,",
                   "    return True, 'always'\n    return False,", "every time-out taken as a NaN exclusion"),
    # --- the stream on the model ---
    "stream_lanes_reversed": ("compare", "        h.load(w.file, w.idx, ast.lanes_to_int(w.data) if isinstance(w.data, list) else w.data)",
                              "        h.load(w.file, w.idx, ast.lanes_to_int(w.data[::-1]) if isinstance(w.data, list) else w.data)",
                              "run_model loads a GRF entry's lanes in reverse order"),
    "stream_no_srf": ("anemos_stream", "    cfg = [HostWrite(n, f, i, v) for n, ((f, i), v) in enumerate(_loads(tr.kernel))]",
                      "    cfg = [HostWrite(n, f, i, v) for n, ((f, i), v) in enumerate(_loads(tr.kernel)) if f[0] == 'G']",
                      "bankside's stream drops the SRF loads (only the model sees it)"),
    # --- the tests' expectations ---
    "expect_neg_zero": ("anemos_kernels", "    return sum(1 << l for l, v in enumerate(x) if 0xFC01 <= v <= 0xFFFF)",
                        "    return sum(1 << l for l, v in enumerate(x) if 0xFC01 <= v <= 0xFFFF or v == 0x8000)",
                        "broken expectation: the masked kernels expect -0 marked"),
}


def apply(name):
    import importlib
    modname, old, new, _ = FAULTS[name]
    mod = importlib.import_module(modname)
    src = inspect.getsource(mod)
    if src.count(old) != 1:
        raise SystemExit(f"fault {name}: the text to replace is in {modname} {src.count(old)} times")
    exec(compile(src.replace(old, new), mod.__file__, "exec"), mod.__dict__)


def pytest_sessionstart(session):
    name = os.environ.get("VS_FAULT")
    if name:
        apply(name)


def run(name, extra=()):
    env = dict(os.environ, VS_FAULT=name, PYTHONPATH=str(Path(__file__).resolve().parent))
    cmd = [sys.executable, "-m", "pytest", *TESTS, "--seed", "1", "-p", "vs_anemos_faults",
           "-q", "-rfE", *extra]
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True)


def main(argv):
    if argv:
        r = run(argv[0], ["--tb=short"])
        print(r.stdout[-6000:])
        return 0
    base = run("")
    print(f"no fault: {base.stdout.strip().splitlines()[-1]}")
    print()
    print("| Fault | What it breaks | Tests that fail |")
    print("|---|---|---|")
    missed = []
    for name, (_, _, _, what) in FAULTS.items():
        r = run(name)
        groups = {}
        for t, param in re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)(?:\[([^\]]*)\])?", r.stdout, flags=re.M):
            groups.setdefault(t, []).append(param)
        if not groups:
            missed.append(name)
        cells = [f"`{t}`" + (f" ({', '.join(sorted(ps))})" if any(ps) else "") for t, ps in sorted(groups.items())]
        print(f"| `{name}` | {what} | {'; '.join(cells) or '**none**'} |", flush=True)
    if missed:
        print(f"\nnot caught: {missed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
