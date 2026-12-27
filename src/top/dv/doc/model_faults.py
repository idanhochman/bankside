"""Faults put into the reference model on purpose, to show its unit tests
catch them. Owner: DV.

Used by model.md and model_cycle.md ("The checks can fail"). Each fault is
one edit of the source of fp16_lane.py, model_core.py, model.py, bank.py
or np_oracle.py, applied in memory to a pytest run (the files on disk are
never touched); the driver runs every model unit test (test_model_*.py)
once per fault and lists the tests that fail. Two groups: the functional
core's faults (#114) and the cycle level's (#115).
Most faults are a plausible misreading of the spec, several of them what
ANEMOS does where bankside differs; the last two break the expectation
(the oracle), not the model.

    .venv/bin/python src/top/dv/doc/model_faults.py              # every fault, a table per group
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
from concurrent.futures import ThreadPoolExecutor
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
    "cfg_while_busy": ("model", "        if out.busy or cin.trig_valid:",
                       "        if cin.trig_valid:",
                       "a configuration write while busy takes effect ([TOP-IF-8])"),
    "no_unwritten_report": ("model", "        for f, i in [] if removed else unwritten:", "        for f, i in []:",
                            "a source read of an entry never written isn't reported ([TOP-ARCH-5])"),
    "reset_clears_rf": ("model", "        self.hist = []\n\n    def _step_before_reset",
                        "        self.hist = []\n        self.rf = mc.RegFiles()\n\n    def _step_before_reset",
                        "reset clears the register files (ANEMOS, [TOP-ARCH-5])"),
    "oracle_maximum": ("np_oracle", "return np.where(np.signbit(x), np.float16(0), x).view(np.uint16).astype(np.uint16)",
                       "return np.maximum(x, np.float16(0)).view(np.uint16).astype(np.uint16)",
                       "broken expectation: the oracle's ReLU is np.maximum(x, 0)"),
    "oracle_fused": ("np_oracle", "        p = h(a) * h(b)\n        return canon(p + h(c))",
                     "        return canon((h(a).astype(np.float64) * h(b) + h(c)).astype(np.float16))",
                     "broken expectation: the oracle's MAD is fused"),
}

# The cycle level (#115): the pipeline, the hazards, reset, busy, the rule
# reports. EXIT's clear ([TOP-ISA-5]) was unobservable in #114's tests; the
# EXIT cases G and H (#155) catch it.
CYCLE_FAULTS = {
    "exit_keeps_loop": ("model_core", "        nxt.update(pc=0, loop_active=0, loop_cnt=0)",
                        "        nxt.update(pc=0)",
                        "EXIT leaves the loop state (ANEMOS), not cleared ([TOP-ISA-5])"),
    "write_in_s4": ("model",
                    "        if e5 is not None and e5.plan.op is not None:\n"
                    "            self._s5(out, e5)\n"
                    "        removed = not cin.rst_n\n"
                    "        port = _WriteThrough(self.rf, out.rf_write)\n"
                    "        if e4 is not None and e4.plan.op is not None:\n"
                    "            self._s4(out, e4, port, removed)\n",
                    "        removed = not cin.rst_n\n"
                    "        port = _WriteThrough(self.rf, out.rf_write)\n"
                    "        if e4 is not None and e4.plan.op is not None:\n"
                    "            self._s4(out, e4, port, removed)\n"
                    "            self._s5(out, e4)\n",
                    "every write in S4, 3 cycles after the slot, not S5 ([TOP-PIPE-1])"),
    "no_s2_write_through": ("model", "self._s2(out, e2, port, cin.bank_rd_data, removed)",
                            "self._s2(out, e2, _WriteThrough(self.rf, None), cin.bank_rd_data, removed)",
                            "S2 reads don't see the S5 write of their cycle ([TOP-HAZ-1])"),
    "no_acc_bypass": ("model", "self._s4(out, e4, port, removed)",
                      "self._s4(out, e4, _WriteThrough(self.rf, None), removed)",
                      "MAC's S4 accumulator read doesn't see the S5 write ([TOP-HAZ-2])"),
    "bank_addr_late": ("model", "out.bank_wr = BankWrite(res.bank_sel, e.row, e.col, res.value)",
                       "out.bank_wr = BankWrite(res.bank_sel, *((self.pipe[0].row, self.pipe[0].col) "
                       "if self.pipe[0] is not None else (e.row, e.col)), res.value)",
                       "a store to the address of a later trigger, not its own ([TOP-ARCH-8])"),
    "bank_read_first": ("bank",
                        "        if wr is not None:\n            self.cols[(wr.sel, wr.row, wr.col)] = wr.data\n"
                        "        rd = out.bank_rd\n",
                        "        rd = out.bank_rd\n        if rd is not None and (rd.sel, rd.row, rd.col) in self.cols:\n"
                        "            self._out = self.cols[(rd.sel, rd.row, rd.col)]\n"
                        "        if wr is not None:\n            self.cols[(wr.sel, wr.row, wr.col)] = wr.data\n"
                        "        if rd is not None and (rd.sel, rd.row, rd.col) in self.cols:\n            return\n",
                        "the v1 bank samples a read before the write on the same edge ([TOP-IF-3])"),
    "reset_drops_s5": ("model", "        if e5 is not None and e5.plan.op is not None:\n            self._s5(out, e5)",
                       "        if e5 is not None and e5.plan.op is not None and cin.rst_n:\n            self._s5(out, e5)",
                       "the entry in S5 in a reset cycle doesn't write ([TOP-IF-4])"),
    "trig_in_reset": ("model", "        if not (cin.trig_valid and cin.rst_n):\n            return None",
                      "        if not cin.trig_valid:\n            return None",
                      "a trigger in a reset cycle is a slot ([TOP-IF-1])"),
    "busy_trig": ("model", "out = CycleOut(defined=True, busy=self._busy(), err_illegal=self.ctl.err_illegal)",
                  "out = CycleOut(defined=True, busy=int(self._busy() or cin.trig_valid), "
                  "err_illegal=self.ctl.err_illegal)",
                  "busy also 1 in the trigger's cycle, option (1b) ([TOP-IF-7])"),
    "busy_writers_only": ("model", "            entry = any(e is not None for e in self.pipe)",
                          "            entry = any(e is not None and e.plan.op is not None for e in self.pipe)",
                          "only entries that write count for busy, option (2b) ([TOP-IF-7])"),
    "haz3_limit_2": ("model", "HAZ3_SLOTS = 3", "HAZ3_SLOTS = 2",
                     "[TOP-HAZ-3] reported only at 1 slot, not below 3"),
    "haz6_limit_3": ("model", "HAZ6_SLOTS = 4", "HAZ6_SLOTS = 3",
                     "[TOP-HAZ-6] reported only below 3 slots, not below 4"),
    "count_across_reset": ("model", "        self.pipe = [None] * 4\n        self.hist = []\n",
                           "        self.pipe = [None] * 4\n",
                           "the hazard slot count goes on across a reset, option (a) of #125"),
    "isa6_any_jump": ("model", "                and plan.jump_pc != self.ctl.loop_set_pc):",
                      "                ):",
                      "[TOP-ISA-6] reported for every JUMP resolved with loop_active = 1, its own too"),
    "no_isa6_report": ("model", "                and plan.jump_pc != self.ctl.loop_set_pc):",
                       "                and False):", "no [TOP-ISA-6] report"),
    "no_isa7_report": ("model", "        if plan.kind == mc.HOLD:", "        if False:", "no [TOP-ISA-7] report"),
    "no_if6_report": ("model", "            self._report(out, None, \"rule-break\", \"TOP-IF-6\",",
                      "            (lambda *a: None)(out, None, \"rule-break\", \"TOP-IF-6\",",
                      "no [TOP-IF-6] report for an ignored configuration write"),
}
GROUPS = {"functional": FAULTS, "cycle": CYCLE_FAULTS}
ALL = {**FAULTS, **CYCLE_FAULTS}


def apply(name):
    modname, old, new, _ = ALL[name]
    mod = importlib.import_module(modname)
    src = inspect.getsource(mod)
    if src.count(old) != 1:
        raise SystemExit(f"fault {name}: the text to replace is in {modname} {src.count(old)} times")
    exec(compile(src.replace(old, new), mod.__file__, "exec"), mod.__dict__)


def pytest_sessionstart(session):
    name = os.environ.get("MODEL_FAULT")
    if name:
        apply(name)


TESTS = [f"src/top/dv/unit/test_model_{t}.py"
         for t in ("ops", "fp", "control", "flags", "cycle", "hazards", "ports")]


def run(name, extra=()):
    env = dict(os.environ, MODEL_FAULT=name, PYTHONPATH=str(Path(__file__).resolve().parent))
    cmd = [sys.executable, "-m", "pytest", *TESTS, "--seed", "1", "-p", "model_faults",
           "-q", "-rf", "-x" if "-x" in extra else "--maxfail=1000",
           *[e for e in extra if e != "-x"]]
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=1800)


def failed_tests(out):
    return sorted(set(re.findall(r"^FAILED \S+?::(\w+)", out, flags=re.M)))


def main(argv):
    """No argument: every fault of both groups, a table per group. One
    fault name: pytest's own output for it. `-j N`: N runs at a time."""
    jobs = 4
    if argv[:1] == ["-j"]:
        jobs, argv = int(argv[1]), argv[2:]
    if argv:
        r = run(argv[0], ["--tb=short"])
        print(r.stdout[-6000:])
        return 0
    names = [""] + list(ALL)
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        res = dict(zip(names, ex.map(run, names)))
    print(f"no fault: {res[''].stdout.strip().splitlines()[-1]}")
    missed = []
    for group, faults in GROUPS.items():
        print()
        print(f"{group}:")
        print()
        print("| Fault | What it breaks | Tests that fail |")
        print("|---|---|---|")
        for name, (_, _, _, what) in faults.items():
            if "the text to replace is in" in res[name].stdout + res[name].stderr:
                raise SystemExit(f"fault {name} could not be applied: its text is gone from the source")
            failed = failed_tests(res[name].stdout)
            if not failed:
                missed.append(name)
            print(f"| `{name}` | {what} | {', '.join(f'`{t}`' for t in failed) or '**none**'} |")
    if missed:
        print(f"\nnot caught: {missed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
