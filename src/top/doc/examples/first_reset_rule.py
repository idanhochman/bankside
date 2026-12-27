#!/usr/bin/env python3
"""The host's reset-first rule of [TOP-IF-13], item 5 (issue #161).

Backs the worked case under [TOP-IF-13] in ../interfaces.md.

The model keeps only what decides whether a host action has a defined
effect before the first reset. Each cycle the host drives rst_n, trig_valid
and cfg_wr_en. The control state (the PC, the loop state, `busy`) is X
(undefined) from power-up until the rising edge that ends the first cycle
with rst_n = 0, and defined from the next cycle on ([TOP-IF-13], items 1
and 5; [TOP-IF-4]). Then:

  - a slot is a cycle with trig_valid = 1 and rst_n = 1 ([TOP-IF-1]); a
    trigger in a cycle with rst_n = 0 is ignored, not a slot, and changes
    nothing ([TOP-IF-1], [CTRL-5]), so its effect is defined even while
    the state is X;
  - a slot while the state is X fetches at an undefined PC: its effect is
    undefined;
  - a configuration write passes the gate only with busy = 0 and
    trig_valid = 0 ([TOP-IF-8]). With trig_valid = 1 it is ignored, which
    is defined, but it breaks [TOP-IF-6]; with trig_valid = 0 and busy = X
    (every cycle up to and including the first reset cycle) its effect is
    undefined.

The two verdicts of #161 for the rule:
  (a) a break is a slot before the first cycle with rst_n = 0, or a cycle
      with cfg_wr_en = 1 up to and including that cycle. A trigger in a
      reset cycle is not a slot and is no break (chosen; what #115's
      reference model does);
  (b) a break is any cycle with trig_valid = 1 or cfg_wr_en = 1 up to and
      including the first cycle with rst_n = 0.

  1. The worked hosts H1 to H4 of interfaces.md, cycle by cycle: the state,
     what each action does, and the verdict of (a) and (b).
  2. Every host sequence of 5 cycles (8^5 = 32768): (a) reports a sequence
     if and only if it has a slot or a configuration write whose effect is
     undefined, or a configuration write with trig_valid = 1 before the end
     of the first reset (a [TOP-IF-6] break too); (b) reports every one (a)
     reports, and more; every sequence (b) adds differs from one that
     neither reports only by triggers in reset cycles, and ends in the same
     state; the sequences are counted.

Run from the repo root:
    .venv/bin/python src/top/doc/examples/first_reset_rule.py
Exits non-zero if a check fails.
"""
import itertools
import sys

X = "X"
fails = 0


def check(ok, msg):
    global fails
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        fails += 1


def run(seq):
    """seq: list of (rst_n, trig_valid, cfg_wr_en). Returns per-cycle rows
    and the final state. The state is the PC and `busy` after the last
    cycle: X before the first reset edge, then the reset values (PC 0,
    busy 0), then the PC advanced by one per slot (enough to tell runs
    apart; busy is set by a slot, [TOP-IF-7])."""
    defined = False
    pc, busy = X, X
    rows = []
    for rst_n, trig, cfg in seq:
        slot = trig == 1 and rst_n == 1
        what = []
        undef = False
        if trig and not rst_n:
            what.append("trigger ignored (TOP-IF-1)")
        if slot:
            if defined:
                what.append(f"slot, fetches CRF[{pc}]")
            else:
                what.append("slot at PC X: undefined")
                undef = True
        if cfg:
            if trig:
                what.append("cfg write ignored (TOP-IF-8; breaks TOP-IF-6)")
            elif not defined:
                what.append("cfg write, busy X: undefined")
                undef = True
            else:
                what.append("cfg write " + ("takes effect" if busy == 0 else "ignored, busy 1"))
        rows.append(dict(rst_n=rst_n, trig=trig, cfg=cfg, pc=pc, busy=busy,
                         slot=slot, undef=undef, defined=defined, what=what))
        # the rising edge that ends the cycle
        if not rst_n:
            defined, pc, busy = True, 0, 0
        elif slot and defined:
            pc, busy = pc + 1, 1
    return rows, (pc, busy)


def first_reset(seq):
    for i, (rst_n, _, _) in enumerate(seq):
        if not rst_n:
            return i
    return len(seq)            # no reset: every cycle is before it


def verdict_a(seq):
    f = first_reset(seq)
    return [i for i, (rst_n, trig, cfg) in enumerate(seq)
            if (i < f and trig and rst_n) or (i <= f and cfg)]


def verdict_b(seq):
    f = first_reset(seq)
    return [i for i, (rst_n, trig, cfg) in enumerate(seq)
            if i <= f and (trig or cfg)]


def show(name, seq, note):
    rows, _ = run(seq)
    a, b = verdict_a(seq), verdict_b(seq)
    print(f"\n{name}: {note}")
    print(" cycle  rst_n trig cfg | PC busy | what happens")
    for i, r in enumerate(rows, 1):
        print(f"   {i}      {r['rst_n']}     {r['trig']}    {r['cfg']}  |"
              f" {str(r['pc']):>2} {str(r['busy']):>4} | {'; '.join(r['what']) or '-'}")
    fmt = lambda v: ", ".join(f"cycle {i + 1}" for i in v) or "no break"
    print(f"   (a): {fmt(a)}    (b): {fmt(b)}")
    return rows, a, b


# 1. The worked hosts ----------------------------------------------------------
print("1. The worked hosts of interfaces.md ([TOP-IF-13], item 5)")
H = {
    "H1": ([(1, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)],
           "trigger held through the first reset cycle (cycle 3)"),
    "H2": ([(1, 0, 0), (1, 1, 0), (0, 0, 0), (1, 1, 0), (1, 0, 0)],
           "a trigger with rst_n = 1 before the first reset (cycle 2)"),
    "H3": ([(1, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1), (1, 1, 0)],
           "a configuration write in the first reset cycle (cycle 3)"),
    "H4": ([(1, 0, 0), (1, 0, 0), (0, 0, 0), (1, 0, 1), (1, 1, 0)],
           "the rule kept: reset in cycle 3, write in 4, trigger in 5"),
}
r1, a1, b1 = show("H1", *H["H1"])
check(a1 == [] and b1 == [2], "H1: (a) no break, (b) a break in cycle 3; the slot in cycle 4 fetches CRF[0] either way")
check(r1[3]["what"] == ["slot, fetches CRF[0]"], "H1: cycle 4 is the first slot, at PC 0")
r2, a2, b2 = show("H2", *H["H2"])
check(a2 == [1] and b2 == [1] and r2[1]["undef"], "H2: both report cycle 2, a slot at an undefined PC")
r3, a3, b3 = show("H3", *H["H3"])
check(a3 == [2] and b3 == [2] and r3[2]["undef"], "H3: both report cycle 3, busy undefined in the write's cycle")
check(r3[3]["what"] == ["cfg write takes effect"], "H3: the write in cycle 4 takes effect (busy 0, trig_valid 0)")
r4, a4, b4 = show("H4", *H["H4"])
check(a4 == [] and b4 == [], "H4: no break under either")

# 2. Every 5-cycle host sequence ----------------------------------------------
print("\n2. Every host sequence of 5 cycles")
N = 5
combos = list(itertools.product((0, 1), repeat=3))
n = n_a = n_b = n_undef = n_cfg_trig = 0
iff_ok = sub_ok = same_ok = True
for seq in itertools.product(combos, repeat=N):
    seq = list(seq)
    n += 1
    rows, final = run(seq)
    a, b = verdict_a(seq), verdict_b(seq)
    f = first_reset(seq)
    undef = [i for i, r in enumerate(rows) if r["undef"]]
    cfg_trig = [i for i, (rst_n, trig, cfg) in enumerate(seq) if i <= f and cfg and trig]
    if bool(a) != bool(undef or cfg_trig) or sorted(set(undef) | set(cfg_trig)) != a:
        iff_ok = False
    if not set(a) <= set(b):
        sub_ok = False
    n_a += bool(a)
    n_b += bool(b)
    n_undef += bool(undef)
    n_cfg_trig += bool(cfg_trig) and not undef
    if b and not a:
        # drop the triggers in reset cycles: neither reports it, same state
        stripped = [(rst_n, trig if rst_n else 0, cfg) for rst_n, trig, cfg in seq]
        if verdict_b(stripped) or verdict_a(stripped) or run(stripped)[1] != final:
            same_ok = False
print(f"   sequences: {n}; reported by (a): {n_a}; by (b): {n_b}; "
      f"added by (b): {n_b - n_a}")
print(f"   with an undefined slot or write: {n_undef}; with only a cfg write "
      f"under trig_valid = 1 (TOP-IF-6) before the end of the first reset: {n_cfg_trig}")
check(iff_ok, "(a) reports exactly the cycles with an undefined effect or a cfg write under trig_valid = 1")
check(sub_ok, "every break under (a) is a break under (b)")
check(same_ok, "every sequence only (b) reports is a sequence neither reports plus triggers "
               "in reset cycles, with the same final state")
check(n_b > n_a, "the options differ")

print(f"\n{'all checks passed' if not fails else f'{fails} check(s) failed'}")
sys.exit(1 if fails else 0)
