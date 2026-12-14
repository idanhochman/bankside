#!/usr/bin/env python3
"""[TOP-HAZ-3] and [TOP-HAZ-6] across a reset (issue #125).

Backs "Counting slots across a reset" in ../theory_of_operation.md.

The model is cycle-level and keeps only what decides which value a read
sees. Each cycle is a trigger with one instruction (a slot, [TOP-IF-1]), a
bubble, or a reset cycle (rst_n = 0; a trigger in it is ignored, [TOP-IF-1]).
A slot issued in cycle c requests its bank source in S1 (c, sampled at the
end of c, a store on the same edge applied first, [TOP-IF-2], [TOP-IF-3]),
reads its register sources in S2 (c+1), a MAC reads its accumulator in S4
(c+3), and every write, a bank store included, is made in S5 (c+4) at the
end of the cycle ([TOP-PIPE-1]); reads of the entry written in the same
cycle see the new value ([TOP-HAZ-1]). The edge that ends a reset cycle r
removes the entries in S2 to S4, issued in r-3 to r-1; the entry in S5 in
cycle r, issued in r-4, still writes at the end of r ([TOP-IF-4], [DP-5]).
Register files and the bank keep their contents ([TOP-ARCH-5]). Values are
lane 0 only, FP16-exact. One bank row; a column is named "BANK@3".

The three ways to count slots across a reset (#125):
  (a) every slot counts, a reset or not (the literal text before #125);
  (b) a reset ends the count: a slot issued before a cycle with rst_n = 0
      is never the producer of a slot issued after it (chosen);
  (c) every slot counts, but only producers that write (not removed by
      the reset).

  1. The worked cases J, K and L of the theory of operation, traced cycle
     by cycle, with what (a), (b) and (c) report.
  2. 20000 random runs with bubbles and resets (seed 12):
     - every register read and bank read returns the newest write to it
       made by the read's cycle ([TOP-HAZ-5], [TOP-HAZ-7]), resets included;
     - every run legal under (b) ends with the same registers and bank
       columns, and every surviving slot computes the same result, as
       in-order execution of the slots that were not removed;
     - legal under (a) implies legal under (b) and under (c), and the runs
       where they differ are counted. (b) and (c) differ both ways: (c) also
       reports a producer in S5 at the reset (case K), and (c) drops a pair
       on the same side of a reset whose producer the reset later removes.

Run from the repo root:
    .venv/bin/python src/top/doc/examples/hazard_reset.py
Exits non-zero if any check fails.
"""
import random
import struct
import sys

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("  FAIL: " + msg)


def f16(x):
    return struct.unpack("<e", struct.pack("<e", x))[0]


def is_bank(e):
    return e.startswith("BANK")


def compute(op, vals, acc=None):
    if op == "MOV":
        return vals[0]
    if op == "ADD":
        return f16(vals[0] + vals[1])
    if op == "MAC":
        return f16(acc + f16(vals[0] * vals[1]))
    raise ValueError(op)


def text(ins):
    if ins[0] == "NOP":
        return "NOP 1"
    return f"{ins[0]} {ins[1]}, " + ", ".join(ins[2])


# A run is a list of cycles: ("T", ins), ("B",) or ("R",).
def run(cycles, init, log=None):
    """Returns (final state, slots, reads, writes). slots: dicts with the
    issue cycle, the instruction, alive (not removed by a reset) and its
    result. reads: (cycle, entry, value). writes: (cycle, entry, value)."""
    regs = dict(init)
    slots, reads, writes = [], [], []
    by_cycle = {}
    for t, cyc in enumerate(cycles + [("B",)] * 4, start=1):
        ev = []
        reset = cyc[0] == "R"
        # S5: the write of the entry issued in t-4, if it survived
        w = by_cycle.get(t - 4)
        view = dict(regs)
        if w is not None and w["alive"] and w["ins"][0] != "NOP":
            view[w["ins"][1]] = w["result"]
        # S2: register sources of the entry issued in t-1
        s = by_cycle.get(t - 1)
        if s is not None and s["alive"] and s["ins"][0] != "NOP":
            op, dst, srcs = s["ins"]
            vals = []
            for e in srcs:
                if is_bank(e):
                    vals.append(s["bank"])
                    ev.append(f"slot {s['n']} S2 bank_rd_data {e} = {s['bank']}")
                else:
                    vals.append(view[e])
                    reads.append((t, e, view[e]))
                    ev.append(f"slot {s['n']} S2 reads {e} = {view[e]}")
            s["vals"] = vals
            if op != "MAC":
                s["result"] = compute(op, vals)
        # S4: MAC accumulator of the entry issued in t-3
        m = by_cycle.get(t - 3)
        if m is not None and m["alive"] and m["ins"][0] == "MAC":
            acc = view[m["ins"][1]]
            reads.append((t, m["ins"][1], acc))
            m["result"] = compute("MAC", m["vals"], acc)
            ev.append(f"slot {m['n']} S4 reads {m['ins'][1]} = {acc}")
        # S1: a new slot, if the cycle has a trigger and rst_n = 1
        if cyc[0] == "T":
            ins = cyc[1]
            sl = {"n": len(slots), "c": t, "ins": ins, "alive": True, "result": None}
            slots.append(sl)
            by_cycle[t] = sl
            ev.append(f"slot {sl['n']} S1 issues {text(ins)}")
            if ins[0] != "NOP":
                for e in ins[2]:
                    if is_bank(e):      # sampled at the end of t, store first
                        sl["bank"] = view[e]
                        reads.append((t, e, view[e]))
                        ev.append(f"slot {sl['n']} S1 bank read {e} (sampled at the end of the cycle: {view[e]})")
        if w is not None and w["alive"] and w["ins"][0] != "NOP":
            writes.append((t, w["ins"][1], w["result"]))
            ev.append(f"slot {w['n']} S5 writes {w['ins'][1]} <- {w['result']}")
        regs = view
        if reset:                       # the edge ends the reset cycle
            gone = [by_cycle[c] for c in (t - 3, t - 2, t - 1) if c in by_cycle]
            for g in gone:
                g["alive"] = False
            ev.append("rst_n = 0: removes " + (", ".join(f"slot {g['n']}" for g in gone) or "nothing"))
        if log is not None and t <= len(cycles):
            kind = {"T": "trigger", "B": "bubble ", "R": "reset  "}[cyc[0]]
            log.append(f"    cycle {t:2} {kind}  " + ("; ".join(ev) if ev else "-"))
    return regs, slots, reads, writes


def in_order(slots, init):
    """The slots that were not removed, one at a time, no pipeline."""
    regs = dict(init)
    res = {}
    for sl in slots:
        if not sl["alive"] or sl["ins"][0] == "NOP":
            continue
        op, dst, srcs = sl["ins"]
        res[sl["n"]] = compute(op, [regs[e] for e in srcs], regs[dst] if op == "MAC" else None)
        regs[dst] = res[sl["n"]]
    return regs, res


def breaks(cycles, slots, mode):
    """[TOP-HAZ-3] (distance 3, register sources) and [TOP-HAZ-6] (distance
    4, bank reads) counted in slots under mode a, b or c. Returns a list of
    (consumer slot, producer slot, rule, k)."""
    resets = [t for t, cyc in enumerate(cycles, start=1) if cyc[0] == "R"]
    out = []
    for j, cj in enumerate(slots):
        if cj["ins"][0] == "NOP":
            continue
        for i in range(j - 1, -1, -1):
            pi = slots[i]
            k = j - i
            if k >= 4:
                break
            if pi["ins"][0] == "NOP":
                continue
            crossed = any(pi["c"] < r < cj["c"] for r in resets)
            if mode == "b" and crossed:
                continue
            if mode == "c" and not pi["alive"]:
                continue
            dst = pi["ins"][1]
            if dst not in cj["ins"][2]:
                continue
            if is_bank(dst) and k < 4:
                out.append((j, i, "TOP-HAZ-6", k))
            elif not is_bank(dst) and k < 3:
                out.append((j, i, "TOP-HAZ-3", k))
    return out


def newest(writes, init, entry, t):
    v = init[entry]
    for c, e, val in writes:
        if e == entry and c <= t:
            v = val
    return v


def show(name, cycles, init, expect):
    print(f"Case {name}")
    print("  before: " + ", ".join(f"{e} = {v}" for e, v in init.items()))
    log = []
    regs, slots, reads, writes = run(cycles, init, log)
    print("\n".join(log))
    ref, _ = in_order(slots, init)
    for e, v in expect.items():
        print(f"  {e} = {regs[e]} (in-order execution of the slots not removed: {ref[e]})")
        check(regs[e] == v, f"case {name}: {e} = {regs[e]}, spec says {v}")
        check(regs[e] == ref[e], f"case {name}: {e} differs from in-order")
    rep = {}
    for mode in "abc":
        b = breaks(cycles, slots, mode)
        rep[mode] = b
        txt = "; ".join(f"slot {j} breaks [{r}], k = {k} from slot {i}" for j, i, r, k in b) or "no report"
        print(f"  ({mode}) {txt}")
    print()
    return rep


def main():
    print("1. Worked cases")
    print()
    A1, M0, B0 = "GRF_A[1]", "SRF_M[0]", "GRF_B[0]"
    # J: the producer is removed by the reset (#125's example).
    rep = show("J: the producer in S2 at the reset", [
        ("T", ("MOV", A1, [M0])),
        ("R",),
        ("T", ("ADD", B0, [A1, A1])),
    ], {A1: 0.5, M0: 2.0, B0: 0.0}, {A1: 0.5, B0: 1.0})
    check([len(rep[m]) for m in "abc"] == [1, 0, 0], "case J reports")
    # K: the producer is in S5 at the reset and writes; bubbles before it.
    rep = show("K: the producer in S5 at the reset", [
        ("T", ("MOV", A1, [M0])),
        ("B",), ("B",), ("B",),
        ("R",),
        ("T", ("ADD", B0, [A1, A1])),
    ], {A1: 0.5, M0: 2.0, B0: 0.0}, {A1: 2.0, B0: 4.0})
    check([len(rep[m]) for m in "abc"] == [1, 0, 1], "case K reports")
    # L: the same for a bank store and a load of its column.
    C3, A0 = "BANK@3", "GRF_A[0]"
    rep = show("L: a bank store in S5 at the reset", [
        ("T", ("MOV", C3, [A1])),
        ("B",), ("B",), ("B",),
        ("R",),
        ("T", ("MOV", A0, [C3])),
    ], {A1: 0.5, C3: 0.75, A0: 0.0}, {C3: 0.5, A0: 0.5})
    check([len(rep[m]) for m in "abc"] == [1, 0, 1], "case L reports")
    rep = show("L': the bank store in S2 at the reset", [
        ("T", ("MOV", C3, [A1])),
        ("R",),
        ("T", ("MOV", A0, [C3])),
    ], {A1: 0.5, C3: 0.75, A0: 0.0}, {C3: 0.75, A0: 0.75})
    check([len(rep[m]) for m in "abc"] == [1, 0, 0], "case L' reports")

    print("2. Random runs (seed 12): 20000 runs of 4 to 14 cycles")
    rng = random.Random(12)
    regs_ = ["GRF_A[0]", "GRF_A[1]", "GRF_B[0]", "SRF_M[0]"]
    cols = ["BANK@3", "BANK@5"]
    vals = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, -1.0]
    n = {"runs": 0, "a": 0, "b": 0, "c": 0, "b_not_a": 0, "b_not_c": 0,
         "c_not_a": 0, "c_not_b": 0, "with_reset": 0, "reads": 0, "b_ok": 0, "a_bad_b_ok_match": 0}
    for _ in range(20000):
        cycles = []
        for _ in range(rng.randint(4, 14)):
            r = rng.random()
            if r < 0.15:
                cycles.append(("R",))
            elif r < 0.35:
                cycles.append(("B",))
            else:
                k = rng.random()
                if k < 0.1:
                    ins = ("NOP",)
                elif k < 0.3:
                    ins = ("MOV", rng.choice(cols), [rng.choice(regs_)])
                elif k < 0.5:
                    ins = ("MOV", rng.choice(regs_), [rng.choice(cols)])
                elif k < 0.7:
                    ins = ("MOV", rng.choice(regs_), [rng.choice(regs_)])
                elif k < 0.85:
                    ins = ("ADD", rng.choice(regs_), [rng.choice(regs_ + cols), rng.choice(regs_)])
                else:
                    ins = ("MAC", "GRF_B[0]", [rng.choice(regs_), rng.choice(regs_)])
                cycles.append(("T", ins))
        init = {e: rng.choice(vals) for e in regs_ + cols}
        final, slots, reads, writes = run(cycles, init)
        n["runs"] += 1
        n["with_reset"] += any(c[0] == "R" for c in cycles)
        for t, e, v in reads:          # [TOP-HAZ-5], [TOP-HAZ-7], resets included
            n["reads"] += 1
            exp = newest(writes, init, e, t)
            check(v == exp, f"read of {e} in cycle {t} = {v}, newest write gives {exp}: {cycles}")
        legal = {m: not breaks(cycles, slots, m) for m in "abc"}
        for m in "abc":
            n[m] += legal[m]
        check(not legal["a"] or legal["c"], f"(a) legal but not (c): {cycles}")
        check(not legal["a"] or legal["b"], f"(a) legal but not (b): {cycles}")
        if legal["c"] and not legal["b"]:
            # (c) drops a pair the reset later removes the producer of
            # (both on the same side of the reset): the report would depend
            # on a reset in a later cycle than the consumer's slot.
            n["c_not_b"] += 1
            for j, i, r, k in breaks(cycles, slots, "b"):
                later = [t for t, cyc in enumerate(cycles, start=1)
                         if cyc[0] == "R" and t > slots[j]["c"]]
                check(not slots[i]["alive"] and later,
                      f"(c) legal, (b) not, producer alive: {cycles}")
        n["b_not_a"] += legal["b"] and not legal["a"]
        n["b_not_c"] += legal["b"] and not legal["c"]
        n["c_not_a"] += legal["c"] and not legal["a"]
        if legal["b"]:
            ref, res = in_order(slots, init)
            same = ref == final and all(sl["result"] == res[sl["n"]] for sl in slots
                                        if sl["alive"] and sl["ins"][0] != "NOP")
            n["b_ok"] += same
            n["a_bad_b_ok_match"] += same and not legal["a"]
            check(same, f"legal under (b) but not in order: {cycles}")
    print(f"  runs: {n['runs']}, with at least one reset: {n['with_reset']}")
    print(f"  reads checked against the newest write by their cycle: {n['reads']}")
    print(f"  legal under (a): {n['a']}, under (c): {n['c']}, under (b): {n['b']}")
    print(f"  legal under (b) and equal to in-order execution of the slots not removed: {n['b_ok']}")
    print(f"  legal under (b), reported under (a): {n['b_not_a']} (all equal to in-order: {n['a_bad_b_ok_match']})")
    print(f"  legal under (b), reported under (c): {n['b_not_c']}")
    print(f"  legal under (c), reported under (a): {n['c_not_a']}")
    print(f"  legal under (c), reported under (b): {n['c_not_b']} (each: a producer the reset removes")
    print("    after the consumer's slot, so (c)'s verdict waits on a later cycle)")
    check(n["b_ok"] == n["b"], "every (b)-legal run in order")
    print()
    print("FAIL" if failures else "all checks pass")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
