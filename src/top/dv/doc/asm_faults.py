"""Faults put into the assembler on purpose, to show the unit tests catch them.

Owner: DV. Used by asm.md ("The checks can fail"). Each fault is one edit of
the source of isa.py, asm.py or spec_cases.py, applied in memory to a pytest
run (the files on disk are never touched); the driver runs the unit tests
once per fault and lists the tests that fail.

    .venv/bin/python src/top/dv/doc/asm_faults.py            # every fault, table
    .venv/bin/python src/top/dv/doc/asm_faults.py haz3_off   # one fault, pytest's own output

As a pytest plugin (`-p asm_faults`, this folder on PYTHONPATH) it applies
the fault named by $ASM_FAULT when the session starts.
"""
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]

# name: (module, exact text, replacement, what it breaks)
FAULTS = {
    "relu_bit": ("isa", "# Operands: name -> code, code -> name, kinds.",
                 'FORMATS["data"]["relu"] = (15, 15)\n',
                 "R at bit 15 (ANEMOS's layout), not the yaml's 12"),
    "srf_twice": ("isa", "return all(sources.count(s) <= 1 for s in SRFS)", "return True",
                  "one_read_per_srf not applied: ADD may read SRF_A twice"),
    "jump_range": ("isa", 'if pc is not None and (imm0 == 0 or imm0 > pc):',
                   'if pc is not None and (imm0 == 0 or imm0 >= pc):',
                   "[TOP-ISA-14] off by one: IMM0 = PC taken as illegal"),
    "mac_src2": ("isa", 'out["src2"] = OPERANDS["GRF_B"] if d.name == "MAC" else 0',
                 'out["src2"] = 0', "MAC's SRC2 written as 0 (ANEMOS's assembler), not GRF_B"),
    "bank_index": ("asm", 'w = isa.put(w, fmt, f + "_idx", 0 if idx is None else idx)',
                   'w = isa.put(w, fmt, f + "_idx", 7 if idx is None else idx)',
                   "a bank operand's index field written as 7, not 0 ([TOP-ISA-9])"),
    "mad_index": ("asm", "if s1_idx is not None and s2_idx is not None and s1_idx != s2_idx:",
                  "if False:", "MAD's index rule not checked ([TOP-ISA-20])"),
    "haz3_off": ("asm", "if e in last and slot - last[e][0] < 3:",
                 "if e in last and slot - last[e][0] < 2:",
                 "[TOP-HAZ-3] distance 2, not 3"),
    "haz4_gone": ("asm", '    writes = {entry("dst")} - {None}\n',
                  '    writes = {entry("dst")} - {None}\n    if d.name == "MAC":\n        reads |= writes\n',
                  "the MAC accumulator counted as a source ([TOP-HAZ-4] lost)"),
    "nop0_zero": ("isa", 'return max(d.fields["imm0"], 1)', 'return d.fields["imm0"]',
                  "NOP 0 counted as no slot ([TOP-ISA-12])"),
    "no_back_edge": ("asm", "active, cnt, pc = True, imm1 - 1, pc - imm0",
                     "active, cnt, pc = True, imm1 - 1, next_pc(pc)",
                     "the loop's back edge not followed"),
    "no_wrap": ("asm", "return 0 if n == CRF_ENTRIES else None", "return None",
                "the PC wrap from 31 to 0 not followed"),
    "isa7_after": ("asm", 'if q is not None and dec[q].name == "JUMP":', "if False:",
                   "[TOP-ISA-7]: a JUMP right after a JUMP not checked"),
    "isa7_target_imm1": ("asm", 'if has_loop and dec[t].name == "JUMP":', 'if dec[t].name == "JUMP":',
                         "[TOP-ISA-7]: a JUMP with IMM1 = 0 given a target (#149's reading, not #145's)"),
    "isa6_body_imm1": ("asm", "        if has_loop:\n            for q in range(t, p):",
                       "        if True:\n            for q in range(t, p):",
                       "[TOP-ISA-6]: a JUMP with IMM1 = 0 given a body"),
    "illegal_jump_counts": ("asm", 'if d.name != "JUMP" or not _jump_ok(d, p):', 'if d.name != "JUMP":',
                            "an illegal JUMP given a target, a body and an 'after' ([TOP-ISA-14] only, #145)"),
    "waiver_leak": ("asm", "blocking = [f for f in findings if f.check not in allow]",
                    "blocking = [f for f in findings if not allow]",
                    "any waiver waives every check"),
    "disasm_relu": ("asm", '("(RELU)" if (ins.relu == "allowed" and f["relu"]) else "")', '""',
                    "the disassembler drops (RELU)"),
    "expect_word": ("spec_cases", 'pairs.append((cells[0].strip("`"), int(word, 16), illegal',
                    'pairs.append((cells[0].strip("`"), int(word, 16) ^ (1 << 12), illegal',
                    "broken expectation: bit 12 of every guide table word flipped"),
    "expect_count": ("spec_cases", "out[m.group(1)] = int(m.group(2))",
                     "out[m.group(1)] = 14 if m.group(1) == 'MAC' else int(m.group(2))",
                     "broken expectation: MAC's count read as the paper's 14"),
}


def apply(name):
    import importlib
    modname, old, new, _ = FAULTS[name]
    mod = importlib.import_module(modname)
    src = inspect.getsource(mod)
    if src.count(old) != 1:
        raise SystemExit(f"fault {name}: the text to replace is in {modname} {src.count(old)} times")
    if name == "relu_bit":
        src = src.replace(old, new + old)
    else:
        src = src.replace(old, new)
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)


def pytest_sessionstart(session):
    name = os.environ.get("ASM_FAULT")
    if name:
        apply(name)


def run(name, extra=()):
    env = dict(os.environ, ASM_FAULT=name,
               PYTHONPATH=str(Path(__file__).resolve().parent))
    cmd = [sys.executable, "-m", "pytest", "src/top/dv/unit", "--seed", "1",
           "-p", "asm_faults", "-q", "-rf", *extra]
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
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", r.stdout, flags=re.M)))
        if not failed:
            missed.append(name)
        print(f"| `{name}` | {what} | {', '.join(f'`{t}`' for t in failed) or '**none**'} |")
    if missed:
        print(f"\nnot caught: {missed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
