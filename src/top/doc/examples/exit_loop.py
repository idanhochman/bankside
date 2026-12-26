#!/usr/bin/env python3
"""When can EXIT find loop_active = 1? ([TOP-ISA-5], [TOP-ISA-31], #155)

[TOP-ISA-5] makes EXIT clear the loop state; ANEMOS's EXIT resets only the
PC. #155 argued that no program can reach EXIT with loop_active = 1, so the
clear could never be seen. This script tests that argument on bankside's
fetch ([TOP-ISA-3], [TOP-ISA-4], [TOP-ISA-8], [TOP-ISA-12], [TOP-ISA-13],
[TOP-ISA-24], [TOP-ISA-26] to [TOP-ISA-28]) and finds where it stops:

  1. With the CRF unchanged since the run last started at PC 0 (reset or
     EXIT), no EXIT slot finds loop_active = 1, counting the loop state a
     JUMP resolved in the same slot leaves ([TOP-ISA-31]). Every run is
     followed until its state repeats, so each verdict covers the run for
     ever, not just a number of slots. At every slot it also checks the
     invariant the guide's proof uses: while loop_active = 1, the word at M
     (the highest PC fetched since the run started) is a JUMP that keeps
     [TOP-ISA-14], or M is the last CRF entry.
     a. the 579194 programs of #155: 1 to 5 words of MOV, EXIT and
        JUMP -a, b (a = 0..3, b = 0..2), then EXIT;
     b. 30000 random full CRFs (32 words, seed 155) of MOV, an illegal
        word, NOP 0..3, EXIT and JUMP -a, b (a = 0..34, b = 0..3): the PC
        wrap, illegal words, illegal JUMPs, held-over JUMPs and nesting.
  2. With host CRF writes between triggers, which [TOP-IF-6] allows
     whenever busy = 0 (so loop_active = 0 and no NOP slots left), EXIT can
     find loop_active = 1. A search over every 4-word CRF of MOV, EXIT and
     JUMP -a, b (a = 1..3, b = 0..2) and every sequence of triggers and
     writes gives the fewest triggers needed, and shows that writes made
     only while the PC is 0 never get there.
  3. The guide's worked cases G and H, traced for bankside (EXIT clears),
     for option 2 of #155 (EXIT sets only PC <- 0) and for ANEMOS. The
     bankside table is checked against the guide's text, and the ANEMOS
     model against the run of ANEMOS's own decoder in anemos_ctrl.out
     (cases G and H of anemos_ctrl.cpp).

Run from the repo root:
    .venv/bin/python src/top/doc/examples/exit_loop.py
Exits non-zero if a check fails.
"""
import heapq
import itertools
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUIDE = HERE.parent / "programmers_guide.md"
ANEMOS_OUT = HERE / "anemos_ctrl.out"

MOV, EXIT, ILL = ("MOV",), ("EXIT",), ("ILL",)
failures = []


def is_jump(w):
    return w[0] == "JUMP"


def keeps14(w, pc):
    return is_jump(w) and 1 <= w[1] <= pc


def slot(crf, st, clear=True):
    """One slot of bankside's fetch. st = (pc, active, cnt, nop_left).

    Returns (new state, kind, fetched PCs, hit), where hit is True for an
    EXIT slot that finds loop_active = 1 after any JUMP resolved in the slot
    (that is, before EXIT's own clear). clear=False is option 2 of #155:
    EXIT sets only PC <- 0, as ANEMOS's does.
    """
    n = len(crf)
    pc, act, cnt, nop = st
    if nop:                                   # [TOP-ISA-12]: a NOP's later slots
        nop -= 1
        return ((pc + 1) % n if not nop else pc, act, cnt, nop), "NOPSLOT", (), False
    fetched = [pc]
    w = crf[pc]
    if is_jump(w):
        if not keeps14(w, pc):                # [TOP-ISA-26]: one-slot NOP
            return ((pc + 1) % n, act, cnt, 0), "ILLJ", fetched, False
        _, imm0, imm1 = w                     # [TOP-ISA-3], [TOP-ISA-13], [TOP-ISA-28]
        if not act and imm1 >= 1:
            act, cnt, taken = True, imm1 - 1, True
        elif not act:
            taken = False
        elif cnt:
            cnt, taken = cnt - 1, True
        else:
            act, cnt, taken = False, 0, False
        pc = pc - imm0 if taken else (pc + 1) % n
        fetched.append(pc)
        w = crf[pc]
        if is_jump(w):                        # [TOP-ISA-27]: NOP 1, JUMP waits
            return (pc, act, cnt, 0), "HOLD", fetched, False
    if w == EXIT:                             # [TOP-ISA-5]
        hit = act
        if clear:
            act, cnt = False, 0
        return (0, act, cnt, 0), "EXIT", fetched, hit
    if w[0] == "NOP":
        k = max(w[1], 1)
        return ((pc + 1) % n if k == 1 else pc, act, cnt, k - 1), "NOP", fetched, False
    return ((pc + 1) % n, act, cnt, 0), ("ILL" if w == ILL else "OP"), fetched, False


def run_forever(crf):
    """Follow the run from reset until its state repeats. Returns
    (EXIT hits, invariant breaks, kinds seen, slots, wrapped)."""
    n = len(crf)
    st, M = (0, False, 0, 0), 0
    seen = set()
    hits = breaks = slots = 0
    kinds, wrapped = set(), False
    while (st, M) not in seen:
        seen.add((st, M))
        prev_pc = st[0]
        st, kind, fetched, hit = slot(crf, st)
        slots += 1
        kinds.add(kind)
        hits += hit
        if kind == "EXIT":
            M = 0                             # the run starts again at PC 0
        else:
            M = max([M] + list(fetched))
            if st[0] == 0 and prev_pc == n - 1 and kind in ("OP", "ILL", "NOP", "NOPSLOT", "ILLJ"):
                wrapped = True
        if st[1] and not (keeps14(crf[M], M) or M == n - 1):
            breaks += 1
    return hits, breaks, kinds, slots, wrapped


def show(w):
    if is_jump(w):
        return f"JUMP -{w[1]}, {w[2]}"
    if w[0] == "NOP":
        return f"NOP {w[1]}"
    return w[0]


# 1a. #155's programs ---------------------------------------------------------
WORDS = [MOV, EXIT] + [("JUMP", a, b) for a in range(4) for b in range(3)]
n = hits = breaks = 0
kinds = set()
for length in range(1, 6):
    for words in itertools.product(WORDS, repeat=length):
        h, b, k, _, _ = run_forever(list(words) + [EXIT])
        n += 1
        hits += h
        breaks += b
        kinds |= k
print("1. No CRF write since the run started at PC 0")
print(f"1a. {n} programs (1 to 5 words of MOV, EXIT, JUMP -0..3, 0..2; then EXIT), each followed")
print(f"    until its state repeats. Slot kinds seen: {', '.join(sorted(kinds))}")
print(f"    EXIT slots that find loop_active = 1: {hits}; invariant breaks: {breaks}")
if n != 579194:
    failures.append(f"1a: {n} programs, #155 has 579194")
if hits or breaks:
    failures.append(f"1a: {hits} hits, {breaks} invariant breaks")

# 1b. Random full CRFs --------------------------------------------------------
rng = random.Random(155)
POOL = ([MOV] * 6 + [ILL] * 2 + [("NOP", k) for k in range(4)] + [EXIT]
        + [None] * 8)                         # None: a random JUMP
progs = hits = breaks = wraps = 0
kinds_b = {}
for _ in range(30000):
    crf = []
    for _ in range(32):
        w = rng.choice(POOL)
        crf.append(w if w else ("JUMP", rng.randrange(35), rng.randrange(4)))
    h, b, k, _, wrapped = run_forever(crf)
    progs += 1
    hits += h
    breaks += b
    wraps += wrapped
    for kind in k:
        kinds_b[kind] = kinds_b.get(kind, 0) + 1
print(f"1b. {progs} random 32-word CRFs (seed 155), each followed until its state repeats")
print("    programs with a slot of each kind: "
      + ", ".join(f"{k} {v}" for k, v in sorted(kinds_b.items())))
print(f"    programs whose PC wraps from 31 to 0: {wraps}")
print(f"    EXIT slots that find loop_active = 1: {hits}; invariant breaks: {breaks}")
if hits or breaks:
    failures.append(f"1b: {hits} hits, {breaks} invariant breaks")
for kind in ("EXIT", "HOLD", "ILL", "ILLJ", "NOP", "NOPSLOT", "OP"):
    if kind not in kinds_b:
        failures.append(f"1b: no program has a {kind} slot")
if not wraps:
    failures.append("1b: no program wraps")

# 2. Host CRF writes between triggers ------------------------------------------
SW = [MOV, EXIT] + [("JUMP", a, b) for a in range(1, 4) for b in range(3)]


def search(write_anywhere):
    """Shortest path over (CRF, fetch state), by (triggers, writes). A write
    is allowed when busy = 0: loop_active = 0 and no NOP slots ([TOP-IF-6],
    [TOP-IF-7]); with write_anywhere False, only at PC 0 as well. It starts
    from a CRF of MOVs at reset: writes at PC 0 then load any CRF. Returns
    (fewest triggers to a hit, the path), or (None, None) if none is reached."""
    start = (tuple([MOV] * 4), (0, False, 0, 0))
    dist, parent = {start: (0, 0)}, {start: None}
    heap = [((0, 0), 0, start)]
    tie = 1
    while heap:
        cost, _, node = heapq.heappop(heap)
        if cost != dist[node]:
            continue
        crf, st = node
        nxt, kind, _, hit = slot(list(crf), st)
        if hit:
            path = []
            while node is not None:
                path.append(node)
                node = parent[node]
            return cost[0] + 1, path[::-1] + [(crf, nxt)]
        cand = [((crf, nxt), (cost[0] + 1, cost[1]))]
        if not st[1] and not st[3] and (write_anywhere or st[0] == 0):
            for i in range(4):
                for w in SW:
                    if w != crf[i]:
                        cand.append(((crf[:i] + (w,) + crf[i + 1:], st), (cost[0], cost[1] + 1)))
        for s2, c2 in cand:
            if s2 not in dist or c2 < dist[s2]:
                dist[s2], parent[s2] = c2, node
                heapq.heappush(heap, (c2, tie, s2))
                tie += 1
    return None, None


best, path = search(write_anywhere=True)
none_at0, _ = search(write_anywhere=False)
print()
print("2. Host CRF writes between triggers, whenever busy = 0 ([TOP-IF-6])")
print(f"   all 4-word CRFs of MOV, EXIT, JUMP -1..3, 0..2, every sequence of triggers and writes")
print(f"   writes only while the PC is 0 (between kernels): EXIT with loop_active = 1 reached: "
      f"{none_at0 is not None}")
print(f"   writes at any PC: reached, in {best} triggers at the fewest. One such path"
      f" (each run of writes shown as its net change):")
print(f"     after reset, CRF {', '.join(show(w) for w in path[0][0])}")
i = 0
while i + 1 < len(path):
    (crf, st), (crf2, st2) = path[i], path[i + 1]
    if crf != crf2:
        j = i + 1
        while j + 1 < len(path) and path[j][0] != path[j + 1][0]:
            j += 1
        end = path[j][0]
        diff = [f"CRF[{k}] <- {show(end[k])}" for k in range(4) if crf[k] != end[k]]
        print(f"     PC {st[0]}, loop_active {int(st[1])}: host writes {', '.join(diff)}"
              f"  (CRF now {', '.join(show(w) for w in end)})")
        i = j
        continue
    _, kind, fetched, hit = slot(list(crf), st)
    print(f"     trigger: PC {st[0]} -> slot {kind} (fetched PCs {list(fetched)}), "
          f"loop_active after {int(st2[1])}" + ("   <- EXIT finds loop_active = 1" if hit else ""))
    i += 1
if none_at0 is not None:
    failures.append("2: reached with writes only at PC 0")
if best is None:
    failures.append("2: not reached with writes")

# 3. Worked cases G and H -------------------------------------------------------
MOV0, MOVB, MOV1 = "MOV GRF_A[0], EVEN_BANK", "MOV GRF_B[0], ODD_BANK", "MOV GRF_A[1], EVEN_BANK"
TXT = {MOV0: MOV, MOVB: MOV, MOV1: MOV, "EXIT": EXIT}


def parse(s):
    if s.startswith("JUMP"):
        a, b = map(int, re.findall(r"\d+", s))
        return ("JUMP", a, b)
    return TXT[s]


KERNEL1 = [MOV0, MOVB, MOV1, "EXIT"]
KERNEL2 = [(0, MOV0), (1, "JUMP -1, 2"), (2, "EXIT")]
CASES = {
    "G": [(1, "EXIT"), (2, "JUMP -2, 1")],
    "H": [(0, "EXIT"), (2, "JUMP -2, 1")],
}
TRIGGERS = {"G": (2, 4), "H": (1, 4)}        # kernel 1 after the writes, kernel 2


def state_txt(st):
    return f"active {int(st[1])}" + (f", cnt {st[2]}" if st[1] else "")


def bankside_case(letter, clear):
    """Rows (step, host, issued, loop state after) and the kernel-2 MOV count."""
    text = list(KERNEL1) + ["NOP 1"] * 28
    crf = [parse(w) if not w.startswith("NOP") else ("NOP", 1) for w in text]
    st = (0, False, 0, 0)
    rows, step, movs = [], 0, 0
    phase, done, loaded = 1, [False], []

    def trig():
        nonlocal st, step, movs
        pc0 = st[0]
        nxt, kind, fetched, _ = slot(crf, st, clear)
        pc = fetched[-1] if fetched else pc0
        step += 1
        if kind == "HOLD":
            issued = "NOP 1"
        else:
            word = text[pc]
            issued = f"PC {pc} {word.split()[0].rstrip(',')}"
            if phase == 2 and not done[0] and pc == 0 and word == MOV0:
                movs += 1
            if phase == 2 and word == "EXIT":
                done[0] = True
        jump = len(fetched) == 2
        if jump:
            issued += f" (JUMP at PC {pc0} {'taken' if fetched[1] < pc0 else 'falls through'})"
        st = nxt
        rows.append((f"{step}", "trigger", issued, state_txt(st)))

    def write(i, w):
        idle = not st[1] and not st[3]
        if phase == 2:
            loaded.append(idle)
        if idle:
            text[i] = w
            crf[i] = parse(w)
        rows.append(("–", f"CRF[{i}] ← `{w}`", "takes effect" if idle else "ignored ([TOP-IF-8]): `busy` = 1", state_txt(st)))

    trig(); trig()
    for i, w in CASES[letter]:
        write(i, w)
    for _ in range(TRIGGERS[letter][0]):
        trig()
    phase = 2
    for i, w in KERNEL2:
        write(i, w)
    for _ in range(TRIGGERS[letter][1]):
        trig()
    return rows, (movs if all(loaded) else "not loaded")


def anemos_case(letter):
    """ANEMOS's control as loop_trace.py models it: every JUMP fetch takes a
    command, EXIT resets only the PC, host writes apply. Returns the
    (PC, word) per command and the kernel-2 MOV count."""
    text = list(KERNEL1)
    pc, act, cnt = 0, False, 0
    out, movs, done = [], 0, [False]

    def command(phase):
        nonlocal pc, act, cnt, movs
        w = parse(text[pc])
        out.append(f"PC {pc} {'JUMP' if is_jump(w) else w[0]}")
        if is_jump(w):
            if not act:
                act, cnt, taken = True, (w[2] - 1) % (1 << 32), True
            elif cnt:
                cnt, taken = cnt - 1, True
            else:
                act, taken = False, False
            pc = pc - w[1] if taken else pc + 1
        elif w == EXIT:
            pc = 0
            if phase == 2:
                done[0] = True
        else:
            if phase == 2 and pc == 0 and not done[0]:
                movs += 1
            pc += 1

    command(1); command(1)
    for i, w in CASES[letter]:
        text[i] = w
    for _ in range(TRIGGERS[letter][0] + 1):  # + the JUMP's own command
        command(1)
    k1 = (act, cnt)
    for i, w in KERNEL2:
        text[i] = w
    for _ in range(4):
        command(2)
    return out, movs, k1


def anemos_run(letter):
    if not ANEMOS_OUT.exists():
        return None
    body = ANEMOS_OUT.read_text().split(f"Case {letter}:")[1].split("\nCase ")[0]
    rows = []
    for line in body.splitlines():
        f = line.split()
        if len(f) >= 7 and f[0].isdigit() and f[1] == "1":
            rows.append(f"PC {f[2]} {f[3]}")
    return rows


print()
print("3. Worked cases G and H of the guide")
guide = GUIDE.read_text()
for letter in ("G", "H"):
    rb, mb = bankside_case(letter, clear=True)
    r2, m2 = bankside_case(letter, clear=False)
    lines = ["| Step | Host | bankside: slot issued | bankside: loop state after | option 2: slot issued | option 2: loop state after |",
             "|---|---|---|---|---|---|"]
    for a, b in zip(rb, r2):
        host = a[1]
        lines.append(f"| {a[0]} | {host} | {a[2]} | {a[3]} | {b[2]} | {b[3]} |")
    table = "\n".join(lines)
    print(f"\nCase {letter}: kernel 1 = {', '.join(KERNEL1)}; after two triggers the host writes "
          + ", ".join(f"CRF[{i}] <- {w}" for i, w in CASES[letter]))
    print(table)
    ra, ma, k1 = anemos_case(letter)
    print(f"  kernel 2's MOV at PC 0 runs: bankside {mb}, option 2 {m2}, ANEMOS {ma}")
    print(f"  ANEMOS after kernel 1: jmp_act {int(k1[0])}, jmp_cnt {k1[1]}; commands: {', '.join(ra)}")
    if table not in guide:
        failures.append(f"case {letter}: the guide's table differs from this trace")
    if (mb, m2, ma) != (3, "not loaded", 1):
        failures.append(f"case {letter}: kernel 2 {(mb, m2, ma)}, expected (3, not loaded, 1)")
    run = anemos_run(letter)
    if run is not None:
        ok = run == ra
        print(f"  ANEMOS model == anemos_ctrl.out case {letter}, {len(run)} commands: {ok}")
        if not ok:
            failures.append(f"case {letter}: ANEMOS model {ra} != run {run}")
        k1_run = re.search(r"kernel 1 ends: jmp_act_reg (\d) jmp_cnt_reg (\d+)",
                           ANEMOS_OUT.read_text().split(f"Case {letter}:")[1])
        if not k1_run or (int(k1_run[1]), int(k1_run[2])) != (int(k1[0]), k1[1]):
            failures.append(f"case {letter}: ANEMOS loop state after kernel 1 differs from the run")

print()
if failures:
    for f in failures:
        print("FAIL", f)
    sys.exit(1)
print("All checks passed.")
