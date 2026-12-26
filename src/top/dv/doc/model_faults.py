"""Faults put into the reference model on purpose, to show its unit tests
catch them. Owner: DV.

Used by model.md ("The checks can fail"). Each fault is one edit of the
source of fp16_lane.py, model_core.py, model.py or np_oracle.py, applied
in memory to a pytest run (the files on disk are never touched); the
driver runs the unit tests once per fault and lists the tests that fail.
Most faults are a plausible misreading of the spec, several of them what
ANEMOS does where bankside differs; the last two break the expectation
(the oracle), not the model.

    .venv/bin/python src/top/dv/doc/model_faults.py              # every fault, table
    .venv/bin/python src/top/dv/doc/model_faults.py fused_mad    # one fault, pytest's own output

As a pytest plugin (`-p model_faults`, this folder on PYTHONPATH) it
applies the fault named by $MODEL_FAULT when the session starts.
"""
import importlib
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]

# name: (module, exact text, replacement, what it breaks)
FAULTS = {
    "fused_mad": ("model_core", "        return fp.add(prod, _vec(vals[2]))",
                  "        import numpy as np\n"
                  "        f = lambda x: fp.u16(x).view(np.float16).astype(np.float64)\n"
                  "        exact = f(_vec(vals[0])) * f(_vec(vals[1])) + f(_vec(vals[2]))\n"
                  "        return fp._canon(exact.astype(np.float16).view(np.uint16))",
                  "MAD fused: one rounding, not two ([TOP-FP-3])"),
    "fused_mac": ("model_core", "        return fp.add(acc, prod)",
                  "        import numpy as np\n"
                  "        f = lambda x: fp.u16(x).view(np.float16).astype(np.float64)\n"
                  "        exact = f(acc) + f(_vec(vals[0])) * f(_vec(vals[1]))\n"
                  "        return fp._canon(exact.astype(np.float16).view(np.uint16))",
                  "MAC fused: one rounding, not two ([TOP-FP-3])"),
    "nan_kept": ("fp16_lane", "    return np.where(nan, np.uint16(CANON_NAN), raw).astype(np.uint16)",
                 "    return raw", "NaN results keep NumPy's bits, not 0x7E00 ([TOP-FP-6])"),
    "neg_zero_plus": ("fp16_lane", "    raw = u16(raw)\n",
                      "    raw = u16(raw)\n    raw = np.where(raw == 0x8000, np.uint16(0), raw)\n",
                      "an arithmetic -0 written as +0 (ANEMOS's bank writes, [TOP-FP-5])"),
    "flush_subnormal": ("fp16_lane", "    raw = u16(raw)\n",
                        "    raw = u16(raw)\n    raw = np.where((raw & 0x7C00) == 0, raw & 0x8000, raw).astype(np.uint16)\n",
                        "subnormal results flushed to zero ([TOP-FP-4])"),
    "relu_value": ("fp16_lane", "return np.where((x & SIGN) != 0, np.uint16(0), x).astype(np.uint16)",
                   "return np.where(_f(x) < 0, np.uint16(0), x).astype(np.uint16)",
                   "ReLU by value < 0 (ANEMOS), not the sign bit ([TOP-FP-8])"),
    "relu_srf_none": ("model_core", "            return int(fp.relu([v])[0]) if op.relu else v",
                      "            return v", "R ignored for an SRF destination (ANEMOS, [TOP-ISA-30])"),
    "relu_bank_none": ("model_core", "        return fp.relu(v) if op.relu else v",
                       "        return fp.relu(v) if op.relu and op.dst.kind != 'bank' else v",
                       "R ignored for a bank destination (ANEMOS, [TOP-ISA-30])"),
    "fill_relu": ("model_core", 'relu = bool(isa.INSTRS[d.name].relu == "allowed" and f["relu"])',
                  'relu = bool(d.format == "data" and f["relu"])', "FILL applies R ([TOP-ISA-16] says it is ignored)"),
    "srf_lane1": ("model_core", "            v = src if isinstance(src, int) else int(src[0])",
                  "            v = src if isinstance(src, int) else int(src[1])",
                  "GRF -> SRF takes lane 1, not lane 0 ([TOP-ISA-29])"),
    "no_broadcast": ("fp16_lane", "    return np.full(LANES, int(s) & 0xFFFF, dtype=np.uint16)",
                     "    x = np.zeros(LANES, dtype=np.uint16)\n    x[0] = int(s) & 0xFFFF\n    return x",
                     "an SRF source on lane 0 only, not broadcast ([TOP-ISA-11])"),
    "lane_order": ("fp16_lane", 'return np.frombuffer(int(v).to_bytes(2 * LANES, "little"), dtype="<u2").astype(np.uint16)',
                   'return np.frombuffer(int(v).to_bytes(2 * LANES, "little"), dtype="<u2").astype(np.uint16)[::-1]',
                   "lanes read in the wrong order: lane 0 at the top bits ([TOP-ISA-29])"),
    "mad_addend_idx": ("model_core", 'srcs.append(Operand("SRF_A", f["src1_idx"]))',
                       'srcs.append(Operand("SRF_A", f["dst_idx"]))',
                       "MAD's addend indexed by DST#, not SRC1# ([TOP-ISA-20])"),
    "mac_acc_entry": ("model_core", 'return ("GRF_B", self.dst.idx) if self.name == "MAC" else None',
                      'return ("GRF_B", 0) if self.name == "MAC" else None',
                      "MAC accumulates into GRF_B[0], not GRF_B[DST#] ([TOP-ISA-21])"),
    "nop0_256": ("model_core", 'n = max(isa.get(w, "control", "imm0"), 1)',
                 'n = isa.get(w, "control", "imm0") or 256',
                 "NOP 0 lasts 256 slots (ANEMOS), not 1 ([TOP-ISA-12])"),
    "imm1_zero_taken": ("model_core", "            taken = imm1 >= 1\n",
                        "            taken = True\n",
                        "a JUMP with IMM1 = 0 taken (ANEMOS), not never taken ([TOP-ISA-13])"),
    "loop_once_less": ("model_core", "nxt.update(loop_active=1, loop_cnt=imm1 - 1, loop_set_pc=pc)",
                       "nxt.update(loop_active=1, loop_cnt=max(imm1 - 2, 0), loop_set_pc=pc)",
                       "the body runs IMM1 times, not IMM1 + 1 ([TOP-ISA-3])"),
    "hold_skips": ("model_core", "            nxt.update(pc=a1)\n",
                   "            nxt.update(pc=_inc(a1))\n",
                   "a held-over JUMP skipped, option (b) of [TOP-ISA-27]"),
    "ill_no_flag": ("model_core", "nxt.update(pc=_inc(p), err_illegal=1)", "nxt.update(pc=_inc(p))",
                    "an illegal word doesn't set err_illegal ([TOP-ISA-24])"),
    "illj_taken": ("model_core", "        if imm0 == 0 or imm0 > pc:",
                   "        if imm0 == 0:",
                   "IMM0 > PC not illegal ([TOP-ISA-26]): the JUMP wraps"),
    "pc_no_wrap": ("model_core", "PC_MOD = CRF_ENTRIES ", "PC_MOD = 2 * CRF_ENTRIES ",
                   "PC + 1 doesn't wrap from 31 to 0 ([TOP-ISA-8])"),
    "cfg_while_busy": ("model", "        if cin.cfg_wr_en and not out.busy and not cin.trig_valid:",
                       "        if cin.cfg_wr_en and not cin.trig_valid:",
                       "a configuration write while busy takes effect ([TOP-IF-8])"),
    "no_unwritten_report": ("model", "            for f, i in unwritten:", "            for f, i in []:",
                            "a source read of an entry never written isn't reported ([TOP-ARCH-5])"),
    "reset_clears_rf": ("model", "        self.issued = []\n\n    def _step_before_reset",
                        "        self.issued = []\n        self.rf = mc.RegFiles()\n\n    def _step_before_reset",
                        "reset clears the register files (ANEMOS, [TOP-ARCH-5])"),
    "oracle_maximum": ("np_oracle", "return np.where(np.signbit(x), np.float16(0), x).view(np.uint16).astype(np.uint16)",
                       "return np.maximum(x, np.float16(0)).view(np.uint16).astype(np.uint16)",
                       "broken expectation: the oracle's ReLU is np.maximum(x, 0)"),
    "oracle_fused": ("np_oracle", "        p = h(a) * h(b)\n        return canon(p + h(c))",
                     "        return canon((h(a).astype(np.float64) * h(b) + h(c)).astype(np.float16))",
                     "broken expectation: the oracle's MAD is fused"),
}

# A fault no test can catch, kept apart: see model.md, "Not verified".
UNOBSERVABLE = {
    "exit_keeps_loop": ("model_core", "        nxt.update(pc=0, loop_active=0, loop_cnt=0)",
                        "        nxt.update(pc=0)",
                        "EXIT leaves the loop state (ANEMOS), not cleared ([TOP-ISA-5])"),
}


def apply(name):
    modname, old, new, _ = {**FAULTS, **UNOBSERVABLE}[name]
    mod = importlib.import_module(modname)
    src = inspect.getsource(mod)
    if src.count(old) != 1:
        raise SystemExit(f"fault {name}: the text to replace is in {modname} {src.count(old)} times")
    exec(compile(src.replace(old, new), mod.__file__, "exec"), mod.__dict__)


def pytest_sessionstart(session):
    name = os.environ.get("MODEL_FAULT")
    if name:
        apply(name)


def run(name, extra=()):
    env = dict(os.environ, MODEL_FAULT=name, PYTHONPATH=str(Path(__file__).resolve().parent))
    tests = [f"src/top/dv/unit/test_model_{t}.py" for t in ("ops", "fp", "control", "flags")]
    cmd = [sys.executable, "-m", "pytest", *tests, "--seed", "1", "-p", "model_faults",
           "-q", "-rf", "-x" if "-x" in extra else "--maxfail=1000",
           *[e for e in extra if e != "-x"]]
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=1200)


def failed_tests(out):
    return sorted(set(re.findall(r"^FAILED \S+?::(\w+)", out, flags=re.M)))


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
        failed = failed_tests(run(name).stdout)
        if not failed:
            missed.append(name)
        print(f"| `{name}` | {what} | {', '.join(f'`{t}`' for t in failed) or '**none**'} |")
    print()
    for name, (_, _, _, what) in UNOBSERVABLE.items():
        failed = failed_tests(run(name).stdout)
        print(f"unobservable `{name}` ({what}): tests that fail: {', '.join(failed) or 'none'}")
    if missed:
        print(f"\nnot caught: {missed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
