#!/usr/bin/env python3
"""The fp16_mul oracle's self-check, with no RTL and no simulator. Owner: DV.

Checks (testplan src/fp16_mul/dv/README.md, "The oracle"):

1. the oracle against the spec's 43 worked cases: their `p` column (NaN as
   0x7E00), and NumPy's raw bits against the NumPy column, so this NumPy
   behaves like the one the spec used;
2. the stimulus builders C1 to C5 against the pair counts, result-class
   counts and exact-tie counts that the spec's fmul_check.out prints;
3. the testplan's own sets: their pair counts, and the ties' counts.

Run from the repo root, with NumPy (the venv has it):

    .venv/bin/python src/fp16_mul/dv/env/selfcheck.py

Exits 1 on any failure. The cocotb tests rerun check 1 before their first
vector (`worked_case_check`).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "common", "dv", "env"))  # shared
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import stimulus as st  # noqa: E402
from fp16 import (CANON_NAN, class_counts, exact_product, exact_tie,  # noqa: E402
                  oracle, u16)
from spec_tables import check_counts, worked_cases  # noqa: E402


def worked_case_check():
    """The oracle against the worked cases. Returns a list of failure lines."""
    rows = worked_cases()
    a = u16([r.a for r in rows])
    b = u16([r.b for r in rows])
    expected, raw = oracle(a, b)
    bad = []
    for r, e, w in zip(rows, expected, raw):
        if int(e) != r.p:
            bad.append(f"{r}: oracle gives 0x{int(e):04X}, the spec's p 0x{r.p:04X}")
        if int(w) != r.numpy_bits:
            bad.append(f"{r}: NumPy gives 0x{int(w):04X}, the spec's NumPy column "
                       f"0x{r.numpy_bits:04X}")
    return bad


def spec_ties(a, b):
    """Ties counted as fmul_check.out counts them: below 65520 only."""
    tie, _ = exact_tie(a, b)
    return int(np.sum(tie & (np.abs(exact_product(a, b)) < 65520.0)))


def main():
    failures = 0

    def check(ok, msg, detail=()):
        nonlocal failures
        print(("ok   " if ok else "FAIL ") + msg)
        for d in list(detail)[:10]:
            print("       " + d)
        failures += not ok

    print("== 1. The oracle against the worked cases")
    bad = worked_case_check()
    check(not bad, f"{len(worked_cases())} worked cases: the oracle = the p column "
          "(NaN as 0x7E00), NumPy's raw bits = the NumPy column", bad)

    print("== 2. The structured sets against fmul_check.out")
    counts = check_counts()
    for name, build in (("C1", st.c1_specials), ("C2", st.c2_exponent_grid),
                        ("C3", st.c3_subnormals), ("C4", st.c4_bounds)):
        a, b = build()
        expected, _ = oracle(a, b)
        got = {"pairs": len(a), "classes": class_counts(expected), "ties": spec_ties(a, b)}
        want = counts[name]
        check(got == want, f"{name}: {got['pairs']} pairs; results {got['classes']}; "
              f"exact ties {got['ties']}", [f"fmul_check.out: {want}"] if got != want else [])
    a, b, odd = st.c5_ties()
    c5 = {"ties": len(a), "odd_below": int(odd.sum()), "even_below": int((~odd).sum())}
    check(c5 == counts["C5"], f"C5: {c5}",
          [f"fmul_check.out: {counts['C5']}"] if c5 != counts["C5"] else [])

    print("== 3. The testplan's sets")
    sizes = {
        "test_worked_cases (both orders)": (2 * len(worked_cases()), 86),
        "test_class_matrix": (len(st.class_matrix()[0]), 676),
        "test_ties": (len(st.ties()[0]), 6919),
        "test_no_state sequences": (len(worked_cases()) * len(st.PREDECESSORS), 688),
        "test_specials (C1)": (len(st.c1_specials()[0]), 1703936),
        "test_nan_classes": (len(st.nan_classes()[0]), 4251588),
        "test_exponent_grid (C2)": (len(st.c2_exponent_grid()[0]), 276768),
        "test_subnormals (C3)": (len(st.c3_subnormals()[0]), 190278),
        "test_bounds (C4)": (len(st.c4_bounds()[0]), 301048),
    }
    for name, (got, want) in sizes.items():
        check(got == want, f"{name}: {got} pairs (testplan: {want})")
    _, _, n65520, n2m25 = st.bound_ties()
    check((n65520, n2m25) == (352, 24),
          f"pairs with exact product 65520: {n65520} (testplan 352), 2^-25: {n2m25} (24)")
    ta, tb = st.ties()
    check(bool(np.all(exact_tie(ta, tb)[0])), "every test_ties pair is an exact tie")
    expected, _ = oracle(*st.nan_classes())
    check(bool(np.all(expected == CANON_NAN)),
          "every test_nan_classes pair has the oracle's expected 0x7E00")

    print("PASS" if not failures else f"FAIL ({failures})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
