#!/usr/bin/env python3
"""The fp16_add oracles' self-check, with no RTL and no simulator. Owner: DV.

Checks (testplan src/fp16_add/dv/README.md, "The oracle"):

1. both oracles against the spec's 49 worked cases (`s`, NaN as 0x7E00) and
   NumPy's raw bits against the NumPy column, so this NumPy behaves like the
   one the spec used; the model's exact sum against the exact-sum column;
   and the six double-rounding rows D1 to D6 (`s` and the float32 column);
2. the stimulus builders C1 to C5 and C7 against the pair counts,
   result-class counts, tie counts and inexact-float32 counts that the
   spec's fadd_check.out prints;
3. the testplan's own sets: their pair counts, and the counts the testplan
   took from a throwaway script in #77 (recomputed here);
4. the reference model against NumPy on every set the tests apply, NaN as
   a class: 0 differences allowed.

Run from the repo root, with NumPy (the venv has it):

    .venv/bin/python src/fp16_add/dv/env/selfcheck.py

With --exhaustive it also runs check 5: the model against NumPy on all
2^32 pairs, NaN as a class, with the result counts the spec prints (zero
63490, of which one -0; NaN 263987198; ...). It took 1 h 26 min and peaked
at 0.95 GB on a 4-CPU, 4 GB host (#78), so run it alone.

Exits 1 on any failure. The cocotb tests rerun check 1 before their first
vector (`worked_case_check`).
"""
import os
import sys
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "common", "dv", "env"))  # shared
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import stimulus as st  # noqa: E402
from fadd import (CANON_NAN, class_counts, classify, f32_inexact, is_nan,  # noqa: E402
                  model, numpy_sum, oracle, u16, units)
from spec_tables import check_counts, double_rounding_rows, worked_cases  # noqa: E402


def worked_case_check():
    """Both oracles against the worked cases and D1 to D6. Returns a list of
    failure lines (empty when all hold)."""
    rows = worked_cases()
    a = u16([r.a for r in rows])
    b = u16([r.b for r in rows])
    exp_np, exp_model, raw = oracle(a, b)
    swapped = model(b, a).s
    bad = []
    for r, e, m, w, sw, ua, ub in zip(rows, exp_np, exp_model, raw, swapped,
                                      units(a), units(b)):
        if int(e) != r.s:
            bad.append(f"{r}: NumPy (NaN as 0x7E00) gives 0x{int(e):04X}, the spec's s")
        if int(m) != r.s:
            bad.append(f"{r}: the model gives 0x{int(m):04X}, the spec's s")
        if int(sw) != r.s:
            bad.append(f"{r}: the model, swapped, gives 0x{int(sw):04X}, the spec's s")
        if int(w) != r.numpy_bits:
            bad.append(f"{r}: NumPy gives 0x{int(w):04X}, the spec's NumPy column "
                       f"0x{r.numpy_bits:04X}")
        if r.exact is not None and Fraction(int(ua) + int(ub), 1 << 24) != r.exact:
            bad.append(f"{r}: the model's exact sum {int(ua) + int(ub)}*2^-24, "
                       f"the spec's {r.exact}")
    drs = double_rounding_rows()
    a = u16([r.a for r in drs])
    b = u16([r.b for r in drs])
    exp_np, exp_model, _ = oracle(a, b)
    va, vb = (u16(x).view(np.float16).astype(np.float32) for x in (a, b))
    f32 = va + vb
    for r, e, m, f, ua, ub in zip(drs, exp_np, exp_model, f32, units(a), units(b)):
        exact = Fraction(int(ua) + int(ub), 1 << 24)
        if int(e) != r.s or int(m) != r.s:
            bad.append(f"{r}: NumPy 0x{int(e):04X}, model 0x{int(m):04X}, the spec's s")
        if exact != r.exact:
            bad.append(f"{r}: exact sum {exact}, the spec's {r.exact}")
        want_f32 = exact if r.f32 is None else r.f32
        if Fraction(float(f)) != want_f32 or (r.f32 is not None and r.f32 == exact):
            bad.append(f"{r}: float32 sum {Fraction(float(f))}, the spec's column "
                       f"{'exact' if r.f32 is None else r.f32}")
    return bad


def ties_counts(up):
    return {"ties": len(up), "up": int(up.sum()), "down": int((~up).sum())}


def main():
    failures = 0

    def check(ok, msg, detail=()):
        nonlocal failures
        print(("ok   " if ok else "FAIL ") + msg)
        for d in list(detail)[:10]:
            print("       " + d)
        failures += not ok

    print("== 1. Both oracles against the worked cases and D1 to D6")
    bad = worked_case_check()
    check(not bad, f"{len(worked_cases())} worked cases and "
          f"{len(double_rounding_rows())} D rows: NumPy (NaN as 0x7E00) = model = s, "
          "both orders; NumPy's raw bits = the NumPy column; exact sums and float32 "
          "sums = the spec's columns", bad)

    print("== 2. The structured sets against fadd_check.out")
    counts = check_counts()
    for name, build in (("C1", st.c1_specials), ("C2", st.c2_exponent_grid),
                        ("C3", st.c3_subnormals), ("C4", st.c4_bounds),
                        ("C7", st.c7_double_rounding)):
        a, b = build()
        s = model(a, b).s
        got = {"pairs": len(a), "classes": class_counts(s),
               "inexact32": int(f32_inexact(a, b).sum())}
        want = counts[name]
        check(got == want, f"{name}: {got['pairs']} pairs; results {got['classes']}; "
              f"inexact float32 sums {got['inexact32']}",
              [f"fadd_check.out: {want}"] if got != want else [])
    _, _, up = st.c5_ties()
    c5 = ties_counts(up)
    check(c5 == counts["C5"], f"C5: {c5}",
          [f"fadd_check.out: {counts['C5']}"] if c5 != counts["C5"] else [])

    print("== 3. The testplan's sets")
    ta, tb, tup, fam = st.ties()
    sizes = {
        "test_worked_cases (both orders)": (2 * len(worked_cases()), 98),
        "test_class_matrix": (len(st.class_matrix()[0]), 676),
        "test_zero_sums": (len(st.zero_sums()[0]), 63490),
        "test_no_state sequences": (len(worked_cases()) * len(st.PREDECESSORS), 784),
        "test_specials (C1)": (len(st.c1_specials()[0]), 1703936),
        "test_nan_classes": (len(st.nan_classes()[0]), 4251590),
        "test_exponent_grid (C2)": (len(st.c2_exponent_grid()[0]), 276768),
        "test_subnormals (C3 and the subnormal pairs)": (len(st.subnormals()[0]), 4376394),
        "test_ties": (len(ta), 2363389),
        "test_bounds (C4 and negated)": (len(st.bounds()[0]), 412656),
        "test_double_rounding (D rows both orders, C7)":
            (2 * len(double_rounding_rows()) + len(st.c7_double_rounding()[0]), 417804),
    }
    for name, (got, want) in sizes.items():
        check(got == want, f"{name}: {got} pairs (testplan: {want})")

    fams = {i: ties_counts(tup[fam == i]) for i in range(4)}
    check(fams[1] == fams[0], f"C5 negated: {fams[1]} (testplan: C5's 786432)")
    check(fams[2] == {"ties": 786431, "up": 392959, "down": 393472},
          f"C5 with b negative: {fams[2]['ties']} ties, {fams[2]['up']} away from zero, "
          f"{fams[2]['down']} toward it (testplan: 786431, 392959, 393472)")
    check(fams[3]["ties"] == 4094,
          f"lowest-binade ties: {fams[3]['ties']} of 4096 pairs (testplan: 4094; "
          f"{fams[3]['up']} up, {fams[3]['down']} down)")
    a, b = st.lowest_binade_ties()[:2]
    pairs = set(zip(*(x.tolist() for x in st.lowest_binade_pairs())))
    missing = sorted(pairs - set(zip(a.tolist(), b.tolist())))
    check(missing == [(0x0800, 0x8001), (0x8800, 0x0001)],
          "the two lowest-binade pairs that are not ties: "
          + ", ".join(f"(0x{x:04X}, 0x{y:04X})" for x, y in missing)
          + " (testplan: +-2^-13 -+ 2^-24, exact)")
    check(bool(np.all(model(ta, tb).tie)), "every test_ties pair is an exact tie")
    check(not np.any(model(ta, tb).s & 1), "every test_ties result has an even m")

    za, zb = st.zero_sums()
    zs = model(za, zb).s
    n_neg = int(np.sum(zs == 0x8000))
    check(int(np.sum(zs == 0)) == 63489 and n_neg == 1
          and bool(np.all(zs[(za == 0x8000) & (zb == 0x8000)] == 0x8000)),
          f"test_zero_sums: {int(np.sum(zs == 0))} +0 and {n_neg} -0, (0x8000, 0x8000) "
          "(testplan: 63489 and 1)")

    sa, sb = st.subnormal_pairs()
    ss = model(sa, sb).s
    check(np.array_equal(ss, st.subnormal_exact(sa, sb)),
          "every subnormal pair's model sum = |ma +- mb| with its sign (exact)")
    got = class_counts(ss)
    want = {"subnormal": 3136518, "normal": 1047552, "zero": 2046}
    check(got == want and bool(np.all(ss[ss & 0x7FFF == 0] == 0)),
          f"the subnormal pairs' results: {got}, every zero +0 (testplan: {want})")

    ba, bb = st.bounds()
    h = len(ba) // 2
    bs = model(ba, bb).s
    want_c4 = {"Inf": 25086, "normal": 106490, "subnormal": 43008, "zero": 31744}
    mirror = np.where(bs[:h] == 0, 0, bs[:h] ^ 0x8000)
    check(class_counts(bs[:h]) == want_c4 and np.array_equal(bs[h:], mirror),
          f"test_bounds: C4 half {class_counts(bs[:h])}; the negated half mirrors it, "
          "its zeros +0")

    c7a, c7b = st.c7_double_rounding()
    check(int(f32_inexact(c7a, c7b).sum()) == 149248,
          "C7: 149248 pairs with an inexact float32 sum, so NumPy rounds twice on them")

    na, nb = st.nan_classes()
    e_np, e_model, _ = oracle(na, nb)
    check(bool(np.all(e_np == CANON_NAN) and np.all(e_model == CANON_NAN)),
          "every test_nan_classes pair: both expected values 0x7E00")

    print("== 4. The reference model against NumPy on every set, NaN as a class")
    sets = {
        "worked cases": (u16([r.a for r in worked_cases()]), u16([r.b for r in worked_cases()])),
        "class matrix": st.class_matrix(),
        "zero sums": st.zero_sums(),
        "C1 specials": st.c1_specials(),
        "NaN classes": st.nan_classes(),
        "C2 exponent grid": st.c2_exponent_grid(),
        "subnormals": st.subnormals(),
        "ties": (ta, tb),
        "bounds": st.bounds(),
        "C7": st.c7_double_rounding(),
        "sweep draws (seed 1, 2^20)": st.sweep_pairs(np.random.default_rng(1), 1 << 20),
    }
    for name, (a, b) in sets.items():
        raw = numpy_sum(a, b)
        s = model(a, b).s
        diff = np.where(is_nan(raw), ~is_nan(s) | (s != CANON_NAN), raw != s)
        check(not diff.any(), f"{name}: model = NumPy on {len(a)} pairs, "
              f"{int(diff.sum())} differ",
              [f"0x{int(x):04X} + 0x{int(y):04X}: model 0x{int(m):04X}, NumPy 0x{int(w):04X}"
               for x, y, m, w in zip(a[diff], b[diff], s[diff], raw[diff])])

    if "--exhaustive" in sys.argv:
        print("== 5. All 2^32 pairs: the model against NumPy, NaN as a class")
        ys = np.arange(0x10000, dtype=np.int64)
        n_diff, neg0, cls_total, step = 0, 0, np.zeros(5, dtype=np.int64), 64
        for lo in range(0, 0x10000, step):
            a = u16(np.repeat(np.arange(lo, lo + step), 0x10000))
            b = u16(np.tile(ys, step))
            raw = numpy_sum(a, b)
            m = model(a, b).s
            n_diff += int(np.sum(np.where(is_nan(raw), m != CANON_NAN, raw != m)))
            neg0 += int(np.sum(m == 0x8000))
            cls_total += np.bincount(classify(m), minlength=5)
        names = ["zero", "subnormal", "normal", "Inf", "NaN"]
        got = dict(zip(names, cls_total.tolist()))
        want = {"zero": 63490, "subnormal": 12185254, "normal": 4010090840,
                "Inf": 8640514, "NaN": 263987198}
        check(n_diff == 0, f"4294967296 pairs: model = NumPy, {n_diff} differ")
        check(got == want and neg0 == 1, f"result classes {got}, -0 on {neg0} pair "
              f"(the spec: {want}, -0 on 1)")

    print("PASS" if not failures else f"FAIL ({failures})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
