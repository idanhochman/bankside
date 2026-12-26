"""Faults put into the ANEMOS translator, the streams and the runner on
purpose, to show the unit tests catch them.

Owner: DV. Used by anemos_translate.md ("The checks can fail"). Each fault is
one edit of the source of anemos_translate.py, anemos_stream.py,
anemos_runner.py or spec_cases.py, applied in memory to a pytest run (the
files on disk are never touched); the driver runs the translator and runner
tests once per fault and lists the tests that fail. The runner's faults are
caught only where ANEMOS is built (the runner tests skip themselves
elsewhere).

    .venv/bin/python src/top/dv/doc/anemos_translate_faults.py               # every fault, table
    .venv/bin/python src/top/dv/doc/anemos_translate_faults.py merge_off     # one fault, pytest's output

As a pytest plugin (`-p anemos_translate_faults`, this folder on PYTHONPATH)
it applies the fault named by $TR_FAULT when the session starts.
"""
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
TESTS = ["src/top/dv/unit/test_translate.py", "src/top/dv/unit/test_anemos_runner.py"]

# name: (module, exact text, replacement, what it breaks)
FAULTS = {
    # --- the word ---
    "relu_dropped": ("anemos_translate", 'w = isa.put(w, fmt, "relu", a_get(aw, "bit15"))',
                     'w = isa.put(w, fmt, "relu", 0)', "R not moved to bit 12 (dropped)"),
    "index_unchecked": ("anemos_translate", "        if v > INDEX_MAX:\n", "        if v > 31:\n",
                        "an index above 7 not a reason (its low 3 bits kept)"),
    "bank_index_kept": ("anemos_translate", "        if bank and not (name == \"MAD\" and f == \"src1\"):\n            return 0\n",
                        "        pass\n", "a bank operand's index copied, not written as 0 ([TOP-ISA-9])"),
    "mad_src1_zeroed": ("anemos_translate", 'if bank and not (name == "MAD" and f == "src1"):', "if bank:",
                        "MAD's SRC1# zeroed under a bank SRC1 ([TOP-ISA-20])"),
    "mac_src2_zero": ("anemos_translate", 'isa.OPERANDS["GRF_B"])   # as the assembler', '0)   # as the assembler',
                      "MAC's SRC2 left as ANEMOS's 0, not the assembler's 1"),
    "nop_imm1_kept": ("anemos_translate", 'w = isa.put(w, fmt, "imm0", a_get(aw, "imm0"))          # IMM1',
                      'w = isa.put(isa.put(w, fmt, "imm1", a_get(aw, "imm1")), fmt, "imm0", a_get(aw, "imm0"))  # IMM1',
                      "NOP's IMM1 copied, not written as 0 ([TOP-ISA-25])"),
    # --- NOP insertion and JUMPs ---
    "jump_on_word": ("anemos_translate", "pos[i] - start[t])", "pos[i] - pos[t])",
                     "a JUMP lands on its target word, past the NOP inserted in front of it"),
    "no_cut_back": ("anemos_translate", "    for i in range(len(pads)):\n        while pads[i]:",
                    "    for i in range(0):\n        while pads[i]:", "inserted NOPs not cut back"),
    "haz3_two": ("anemos_translate", 'if role != "acc" and (fl, ix) in last and s.n - last[(fl, ix)][0] < 3:',
                 'if role != "acc" and (fl, ix) in last and s.n - last[(fl, ix)][0] < 2:',
                 "[TOP-HAZ-3] distance 2, not 3"),
    "haz6_off": ("anemos_translate", "for c, sc, sp in reversed(stores):", "for c, sc, sp in []:",
                 "[TOP-HAZ-6] not applied in NOP insertion"),
    "acc_as_source": ("anemos_translate", 'if role != "acc" and (fl, ix) in last', "if (fl, ix) in last",
                      "the MAC accumulator counted as a source ([TOP-HAZ-4] lost)"),
    # --- ANEMOS's run and the timing table ---
    "jump_free": ("anemos_translate", "steps, active = run_steps(base, 1)", "steps, active = run_steps(base, 0)",
                  "ANEMOS's JUMP fetch takes no command ([TOP-ISA-4])"),
    "nop_long": ("anemos_translate", 'for _ in range(d.fields["imm0"] - 1):', 'for _ in range(d.fields["imm0"]):',
                 "NOP n lasts n + 1 slots ([TOP-ISA-12])"),
    "loop_extra": ("anemos_translate", "active, cnt, pc = True, imm1 - 1, pc - imm0",
                   "active, cnt, pc = True, imm1, pc - imm0", "a loop runs once more ([TOP-ISA-3])"),
    "bank_base0": ("anemos_translate", "base = 1 if a.has_bank else 0", "base = 0",
                   "timing table: a bank operand doesn't delay the reads"),
    "mad_lat1": ("anemos_translate", 'lat = base + (2 if d.name in ("MAD", "MAC") else 1)', "lat = base + 1",
                 "timing table: MAD and MAC write after 1 cycle, not 2"),
    "srf_two_ports": ("anemos_translate", '"SRF_M": "SRF", "SRF_A": "SRF"}', '"SRF_M": "SRF_M", "SRF_A": "SRF_A"}',
                      "SRF_M and SRF_A as two read ports (ANEMOS has one)"),
    "acc_port_off": ("anemos_translate", "if a[4] != b[4] and (a[2], a[3]) != (b[2], b[3]):",
                     'if a[4] != b[4] and (a[2], a[3]) != (b[2], b[3]) and "acc" not in (a[6], b[6]):',
                     "the GRF_B-port window (MAC accumulator) not applied"),
    "merge_off": ("anemos_translate", "if a[0] == b[0] and a[1] == b[1]:", "if False:",
                  "two writes to one file in one cycle not excluded"),
    "order_off": ("anemos_translate", "elif (a[2], a[3]) == (b[2], b[3]) and new[0] < old[0]:", "elif False:",
                  "a younger write landing first not excluded"),
    "early_strict": ("anemos_translate", "if w[4] < r[4] and r[0] <= w[0]:", "if w[4] < r[4] and r[0] < w[0]:",
                     "a read in the cycle of an older write taken as seeing it (D21)"),
    "late_off": ("anemos_translate", "if w[4] > r[4] and w[0] < r[0]:", "if False:",
                 "a read after a younger write landed not excluded"),
    "bank_raw_3": ("anemos_translate", "if sc == col and s.n - c < 4:\n                    add(",
                   "if sc == col and s.n - c < 3:\n                    add(",
                   "ANEMOS's bank window 3 commands, not 4"),
    "unwritten_off": ("anemos_translate", "            if (fl, ix) not in written:\n", "            if False:\n",
                      "reads of entries nothing wrote not excluded ([TOP-ARCH-5])"),
    "report_double": ("anemos_translate", "for k in {r.key for r in rs}:", "for k in [r.key for r in rs]:",
                      "a kernel counted once per reason found, not once per reason"),
    # --- the streams ---
    "store_as_rd": ("anemos_stream", "bank, store = a.bank_store, True", "bank, store = a.bank_store, False",
                    "a store sent as RD"),
    "grf_window_3": ("anemos_stream", "GRF_WRITE_CYCLES = 4 ", "GRF_WRITE_CYCLES = 3 ",
                     "3 cycles after a host GRF write, not 4 (D17)"),
    "nop_takes_addr": ("anemos_stream", "        if o is None:\n            row, col = tr.nop_addresses[j]",
                       "        if False:\n            row, col = tr.nop_addresses[j]",
                       "inserted NOP slots take the kernel's addresses"),
    "stores_ignored": ("anemos_stream", "if sc < c and skey == key:", "if False:",
                       "a column read after a store gets the first contents (runner's bank)"),
    # --- the runner (caught only with ANEMOS built) ---
    "even_bus_only": ("anemos_runner", 'r["odd_bus" if c.bank else "even_bus"]', 'r["even_bus"]',
                      "the odd bank's store read from the even bus"),
    "nan_always": ("anemos_runner", "                if nan:\n", "                if True:\n",
                   "every time-out taken as a NaN exclusion"),
    # --- a broken expectation ---
    "expect_word": ("spec_cases", "out.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16)))",
                    "out.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16) ^ (1 << 4)))",
                    "broken expectation: bit 4 of the guide's bankside words flipped"),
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
    name = os.environ.get("TR_FAULT")
    if name:
        apply(name)


def run(name, extra=()):
    env = dict(os.environ, TR_FAULT=name, PYTHONPATH=str(Path(__file__).resolve().parent))
    cmd = [sys.executable, "-m", "pytest", *TESTS, "--seed", "1", "-p", "anemos_translate_faults",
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
        failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", r.stdout, flags=re.M)))
        if not failed:
            missed.append(name)
        print(f"| `{name}` | {what} | {', '.join(f'`{t}`' for t in failed) or '**none**'} |", flush=True)
    if missed:
        print(f"\nnot caught: {missed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
