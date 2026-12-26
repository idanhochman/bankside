#!/usr/bin/env python3
"""[TOP-ISA-6] and [TOP-ISA-7]: the program-text rules against their run-time checks (#145).

Each of the two JUMP programming rules is stated twice in the programmer's
guide ("Programming rules", items 3 and 4): as a rule on the program text,
which the assembler checks, and as a run-time check, which the reference
model and the RTL assertions make on the run. This script models both and
shows how they relate, for every program of up to four words (then EXIT)
built from MOV, EXIT and `JUMP -a, b` with a = 0..3 and b = 0..2.

Text rules (program-text, as chosen in #145):
  - a JUMP at PC p *keeps [TOP-ISA-14]* when 1 <= IMM0 <= p;
  - only a JUMP that keeps [TOP-ISA-14] and has IMM1 >= 1 has a *target*
    (p - IMM0) and a *body* (PCs p - IMM0 to p - 1);
  - [TOP-ISA-6] is broken when a JUMP that keeps [TOP-ISA-14] lies in the
    body of a JUMP;
  - [TOP-ISA-7] is broken when a JUMP word (any) lies at the target of a
    JUMP, or at PC p + 1 of a JUMP at p that keeps [TOP-ISA-14].
Run-time checks (from PC 0 to the first EXIT, at most 200 slots):
  - [TOP-ISA-6]: a JUMP that keeps [TOP-ISA-14] is resolved while
    loop_active = 1, and its PC differs from the PC of the JUMP that last set
    loop_active from 0 to 1;
  - [TOP-ISA-7]: a slot issues the NOP 1 of [TOP-ISA-27].

What it checks:
  1. soundness: a run-time report of a rule means the text breaks that rule;
     the first [TOP-ISA-6] report, and every [TOP-ISA-7] report before it,
     names a pair that breaks it in the text (later reports are counted,
     with the shortest example);
  2. reach: if the run resolves the JUMP whose body holds another JUMP, the
     run reports [TOP-ISA-6]; in a program that keeps [TOP-ISA-6], if the
     run resolves a JUMP that breaks [TOP-ISA-7], the run reports it;
  3. the guide's sentence on when a [TOP-ISA-7] break is also a [TOP-ISA-6]
     break, pair by pair;
  4. case 9 of the guide, and the programs where the options weighed in #145
     differ (counts and one example each).

Run from the repo root:
    .venv/bin/python src/top/doc/examples/jump_rules.py
"""
import itertools
import sys

LIMIT = 200
MOV, EXIT = ("MOV",), ("EXIT",)
WORDS = [MOV, EXIT] + [("JUMP", a, b) for a in range(4) for b in range(3)]


def is_jump(w):
    return w[0] == "JUMP"


def keeps14(prog, p):
    return is_jump(prog[p]) and 1 <= prog[p][1] <= p


def text(prog, body_all=False, target_all=False):
    """Text breaks: (set of (container, other) pairs for ISA-6, same for ISA-7).

    body_all / target_all: the options not chosen, a body (a target) also
    for a JUMP with IMM1 = 0.
    """
    b6, b7 = set(), set()
    for p in range(len(prog)):
        if not keeps14(prog, p):
            continue
        _, imm0, imm1 = prog[p]
        if imm1 >= 1 or body_all:
            for q in range(p - imm0, p):
                if keeps14(prog, q):
                    b6.add((p, q))
        if (imm1 >= 1 or target_all) and is_jump(prog[p - imm0]):
            b7.add((p, p - imm0))
        if p + 1 < len(prog) and is_jump(prog[p + 1]):
            b7.add((p, p + 1))
    return b6, b7


def run(prog):
    """bankside's fetch ([TOP-ISA-3], [TOP-ISA-4], [TOP-ISA-13], [TOP-ISA-26]
    to [TOP-ISA-28]) with the two run-time checks. Returns
    (ISA-6 reports, ISA-7 reports, JUMP PCs resolved, ended at EXIT).
    An ISA-6 report is (PC resolved, PC that set loop_active); an ISA-7
    report is (PC of the JUMP that led on, PC of the waiting JUMP, whether an
    ISA-6 report came first)."""
    pc, active, cnt, loop_pc = 0, False, 0, None
    r6, r7, resolved = [], [], set()
    for _ in range(LIMIT):
        w = prog[pc]
        if is_jump(w):
            if not keeps14(prog, pc):         # [TOP-ISA-26]: one-slot NOP
                pc += 1
                continue
            resolved.add(pc)
            _, imm0, imm1 = w
            if active and loop_pc != pc:
                r6.append((pc, loop_pc))
            if not active and imm1 >= 1:
                active, cnt, loop_pc, taken = True, imm1 - 1, pc, True
            elif not active:                  # [TOP-ISA-13]
                taken = False
            elif cnt:
                cnt, taken = cnt - 1, True
            else:
                active, taken = False, False
            led_from = pc
            pc = pc - imm0 if taken else pc + 1
            if is_jump(prog[pc]):             # [TOP-ISA-27]: the slot is NOP 1
                r7.append((led_from, pc, bool(r6)))
                continue
            w = prog[pc]
        if w == EXIT:                         # [TOP-ISA-5]
            return r6, r7, resolved, True
        pc += 1
    return r6, r7, resolved, False


def show(w):
    return f"JUMP -{w[1]}, {w[2]}" if is_jump(w) else w[0]


def listing(prog):
    return "\n".join(f"    PC {i}  {show(w)}" for i, w in enumerate(prog))


failures = []
n = 0
sound = reach6 = reach7 = pairs = 0
diff_y = diff_x = None
n_y = n_x = n_out = 0
out_ex = None
for length in range(1, 5):
    for words in itertools.product(WORDS, repeat=length):
        prog = list(words) + [EXIT]
        n += 1
        t6, t7 = text(prog)
        r6, r7, resolved, ended = run(prog)
        # 1. soundness. The first ISA-6 report names the JUMP that set
        # loop_active, whose body holds the JUMP resolved. An ISA-7 report
        # with no ISA-6 report before it names the JUMP that led to the
        # waiting one. After an ISA-6 report the run is the outcome of a
        # broken rule ([TOP-ISA-28]): later reports are counted, not paired.
        if r6 and (r6[0][1], r6[0][0]) not in t6:
            failures.append(f"1: first ISA-6 report {r6[0]} not in the text: {prog}")
        for a, b, after6 in r7:
            if not after6 and (a, b) not in t7:
                failures.append(f"1: ISA-7 report {(a, b)} not in the text: {prog}")
        if r7 and not t7:
            failures.append(f"1: ISA-7 reported, text keeps it: {prog}")
        later = len(r6) > 1 and any((q, p) not in t6 for p, q in r6[1:])
        later |= any(after6 and (a, b) not in t7 for a, b, after6 in r7)
        if later:
            n_out += 1
            if out_ex is None or len(prog) < len(out_ex):
                out_ex = prog
        sound += bool(r6 or r7)
        # 2. reach.
        if any(p in resolved for p, _ in t6):
            reach6 += 1
            if not r6:
                failures.append(f"2: ISA-6 container resolved, no report: {prog}")
        if not t6 and any(p in resolved for p, _ in t7):
            reach7 += 1
            if not r7:
                failures.append(f"2: ISA-7 container resolved, no report: {prog}")
        # 3. the guide: a [TOP-ISA-7] pair (p, r) is also a [TOP-ISA-6] break
        # when the JUMP r keeps [TOP-ISA-14] and is p's target or has IMM1 >= 1.
        for p, r in t7:
            pairs += 1
            expect = keeps14(prog, r) and (r < p or prog[r][2] >= 1)
            got = (p, r) in t6 or (r, p) in t6
            if got != expect:
                failures.append(f"3: pair {(p, r)} ISA-6 {got}, guide says {expect}: {prog}")
        # 4. where the options differ, on programs whose run resolves the JUMP.
        y7 = text(prog, target_all=True)[1]
        clean = not any(is_jump(w) and not keeps14(prog, i) for i, w in enumerate(prog))
        if any(p in resolved for p, _ in y7 - t7) and not t6 and not t7:
            n_y += 1
            if clean and (diff_y is None or len(prog) < len(diff_y)):
                diff_y = prog
        x6 = text(prog, body_all=True)[0]
        if any(p in resolved for p, _ in x6 - t6) and not t6 and not t7:
            n_x += 1
            if clean and (diff_x is None or len(prog) < len(diff_x)):
                diff_x = prog

print(f"Programs: {n} (1 to 4 words from MOV, EXIT, JUMP -0..3, 0..2; then EXIT)")
print(f"1. soundness: {sound} programs with a run-time report. A program with a run-time report")
print(f"   of a rule breaks that rule in the text. The first [TOP-ISA-6] report, and every [TOP-ISA-7]")
print(f"   report before it, names a pair that breaks the rule in the text. In {n_out} programs a later")
print(f"   report names a pair that doesn't: once one JUMP has run under another's loop state")
print(f"   ([TOP-ISA-28]), a JUMP with IMM1 = 0 can be taken, and reach what the text can't show.")
print(f"2. reach: {reach6} programs resolve a JUMP whose body holds a JUMP: all report [TOP-ISA-6]")
print(f"          {reach7} programs keep [TOP-ISA-6] and resolve a JUMP breaking [TOP-ISA-7]: all report it")
print(f"3. guide: {pairs} [TOP-ISA-7] pairs; each is a [TOP-ISA-6] break exactly when the guide says")
print()


def uniq(reports):
    seen = []
    for r in reports:
        if r[:2] not in seen:
            seen.append(r[:2])
    return seen or "none"


def case(title, prog, option=None):
    t6, t7 = text(prog)
    r6, r7, _, ended = run(prog)
    print(title)
    print(listing(prog))
    print(f"  text:     [TOP-ISA-6] {sorted(t6) or 'kept'}, [TOP-ISA-7] {sorted(t7) or 'kept'}")
    print(f"  run-time: [TOP-ISA-6] {uniq(r6)}, [TOP-ISA-7] {uniq(r7)}"
          f"{', reaches EXIT' if ended else ', no EXIT in ' + str(LIMIT) + ' slots'}")
    if option == "target":
        print(f"  text if a JUMP with IMM1 = 0 had a target: [TOP-ISA-7] {sorted(text(prog, target_all=True)[1])}")
    if option == "body":
        print(f"  text if a JUMP with IMM1 = 0 had a body: [TOP-ISA-6] {sorted(text(prog, body_all=True)[0])}")
    print()
    return t6, t7, r6, [r[:2] for r in r7]


case("1a. The shortest such program (pairs are (first JUMP's PC, other JUMP's PC);"
     " each distinct report once):", out_ex)

# Case 9 of the guide: breaks [TOP-ISA-7] only, in the text and at run time.
c9 = [MOV, ("JUMP", 1, 1), ("JUMP", 2, 0), EXIT]
t6, t7, r6, r7 = case("4a. Case 9:", c9)
if t6 or r6 or t7 != {(1, 2)} or r7 != [(1, 2)]:
    failures.append("case 9")

print(f"4b. Option 'a target also when IMM1 = 0' (not chosen) adds a [TOP-ISA-7] break the run")
print(f"    never shows in {n_y} programs that keep both rules as chosen and resolve that JUMP.")
print("    Shortest with no illegal JUMP:")
case("", diff_y, "target")
print(f"4c. Option 'a body also when IMM1 = 0' (not chosen) adds a [TOP-ISA-6] break the run")
print(f"    never shows in {n_x} programs that keep both rules as chosen and resolve that JUMP.")
print("    Shortest with no illegal JUMP:")
case("", diff_x, "body")

# The same as 4b and 4c, written in the guide.
ex_y = [MOV, ("JUMP", 1, 1), MOV, ("JUMP", 2, 0), EXIT]
ex_x = [MOV, ("JUMP", 1, 1), MOV, ("JUMP", 3, 0), EXIT]
_, t7y, _, r7y = case("4d. The guide's example for the target clause:", ex_y, "target")
t6x, _, r6x, _ = case("4e. The guide's example for the body:", ex_x, "body")
if t7y or r7y or (3, 1) not in text(ex_y, target_all=True)[1]:
    failures.append("4d")
if t6x or r6x or (3, 1) not in text(ex_x, body_all=True)[0]:
    failures.append("4e")

if failures:
    print("FAIL:", *failures[:20], sep="\n  ")
    sys.exit(1)
print("ok   the text rules and the run-time checks agree as the guide states")
