"""Worked examples for asm.md: the assembler on the guide's own cases.

Owner: DV. Prints, from the merged spec and the code at this commit:
1. the guide's MAD and MAC words taken apart field by field with the yaml's
   bit ranges, as test_asm_zero_fill does;
2. the slot trace of [TOP-HAZ-3] for the theory of operation's case B and
   the guide's ReLU loop (n = 2), as test_rule_* see them;
3. the guide's cases 6 to 9, with the rules each breaks;
4. the program-text rules of [TOP-ISA-6] and [TOP-ISA-7] (#145, #150): the
   guide's worked case where the options differ, and the cases
   test_rule_jump_text_rules adds, with the findings of each.

    .venv/bin/python src/top/dv/doc/asm_toy.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "env"), str(HERE.parent / "unit"),
                str(HERE.parents[2] / "common" / "dv" / "env")]

import asm        # noqa: E402
import isa        # noqa: E402
import spec_cases  # noqa: E402


def fields_table(line):
    w = asm.assemble(line).words[0]
    d = isa.decode(w)
    print(f"`{line}` -> `0x{w:08X}`\n")
    print("| Field | Bits | Value | Why |")
    print("|---|---|---|---|")
    why = {"src2": "MAD: the SRF_A code ([TOP-ISA-23])" if d.name == "MAD"
           else "MAC: GRF_B, as the paper writes it ([TOP-ISA-1])"}
    for name, (msb, lsb) in sorted(isa.FORMATS[d.format].items(), key=lambda kv: -kv[1][0]):
        v = d.fields[name]
        shown = isa.OPERAND_NAMES.get(v, v) if name in ("dst", "src0", "src1", "src2") else v
        reason = why.get(name, "")
        if name.endswith("_idx"):
            op = d.ops.get(name[:-4])
            if op and isa.is_bank(op):
                reason = ("MAD's SRC1#: the addend index ([TOP-ISA-20])" if name == "src1_idx" and d.name == "MAD"
                          else "bank operand: 0 ([TOP-ISA-9])")
        print(f"| {name} | {msb}-{lsb} | {shown} | {reason} |")
    print(f"| unused | 0x{isa.unused_mask(d.format):08X} | 0x{w & isa.unused_mask(d.format):08X} | [TOP-ISA-1] |\n")


def ent(es):
    return ", ".join(f"{f}[{i}]" for f, i in sorted(es)) or "-"


def trace_table(title, src):
    prog = asm.assemble(src, allow=set(asm.WAIVABLE))
    tr = []
    asm.check_rules(prog.words, prog.lines, trace=tr)
    print(f"{title}\n")
    print("| Slot | PC | Instruction | Reads | Writes |")
    print("|---|---|---|---|---|")
    for slot, pc, reads, writes in tr:
        text = asm.disasm(prog.words[pc], pc)[0] if pc is not None else "NOP 1 (held over)"
        print(f"| {slot} | {pc} | `{text}` | {ent(reads)} | {ent(writes)} |")
    print()
    for f in prog.findings:
        print(f"- finding: {f}")
    if not prog.findings:
        print("- no finding")
    print()


def main():
    print("## 1. Encoding\n")
    fields_table("MAD GRF_A[0], GRF_B[1], EVEN_BANK, SRF_A[5]")
    fields_table("MAC GRF_B[0], EVEN_BANK, SRF_M[0]")
    print("## 2. [TOP-HAZ-3] along the run\n")
    trace_table("Theory of operation, case B", spec_cases.theory_case("B"))
    trace_table("Guide, ReLU in place, n = 2", spec_cases.relu_loop(2))
    trace_table("Guide, case 9 (all rules waived): the held-over slot of [TOP-ISA-27]",
                spec_cases.jump_cases()[9])
    print("## 3. The guide's cases 6 to 9\n")
    for k, src in spec_cases.jump_cases().items():
        try:
            asm.assemble(src)
            print(f"- case {k}: accepted")
        except asm.AsmError as e:
            print(f"- case {k}: rejected: " + "; ".join(str(f) for f in e.findings))
    print()
    print("## 4. The JUMP text rules\n")
    trace_table("Guide, JUMP rules, worked case where the options differ: "
                "PC 3's offset points at the JUMP at PC 1, but its IMM1 = 0",
                spec_cases.jump_rules_case())
    m = "MOV GRF_A[0], EVEN_BANK"
    print("| Program (one word per PC; `MOV` is `MOV GRF_A[0], EVEN_BANK`) | Findings | Why |")
    print("|---|---|---|")
    for words, why in JUMP_TEXT_CASES:
        src = "\n".join(m if w == "MOV" else w for w in words) + "\n"
        prog = asm.assemble(src, allow=set(asm.WAIVABLE))
        got = "; ".join(f"{f.rule} at PC {f.pc}" for f in prog.findings) or "none"
        shown = " / ".join(f"`{w}`" for w in words)
        print(f"| {shown} | {got} | {why} |")
    print()


JUMP_TEXT_CASES = [
    (["MOV", "JUMP -1, 1", "MOV", "JUMP -2, 0", "EXIT"],
     "PC 3 has IMM1 = 0: no target, no body"),
    (["MOV", "JUMP -0, 1", "JUMP -2, 1", "EXIT"],
     "PC 1 is illegal: no word after it counts; and an illegal JUMP in PC 2's body isn't [TOP-ISA-6]"),
    (["MOV", "JUMP -1, 1", "JUMP -0, 1", "EXIT"],
     "an illegal JUMP word right after a legal JUMP"),
    (["JUMP -0, 1", "MOV", "JUMP -2, 1", "EXIT"],
     "an illegal JUMP word at a legal JUMP's target (reported at PC 2, the JUMP whose target it is)"),
    (["MOV", "JUMP -1, 1", "JUMP -2, 0", "EXIT"],
     "case 9's shape: PC 2 has IMM1 = 0, so no body holds PC 1"),
    (["MOV", "JUMP -1, 1", "JUMP -2, 1", "EXIT"],
     "the same with IMM1 = 1: PC 2's body (PC 0 to 1) holds PC 1"),
]


if __name__ == "__main__":
    main()
