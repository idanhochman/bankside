"""Functional coverage of fp16_mul's random sweeps. Owner: DV.

Totals across runs belong in coverage bins (the sim skill): `regress` adds
the hits of every passing run. `sample_results` counts each checked pair of
a sweep by the class and sign of the result, and by whether the pair is an
exact tie rounded up or down, and writes coverage.yml in the run folder (the
file the target's opendv.yaml names).
"""
import os

import numpy as np
from cocotb_coverage.coverage import CoverPoint, coverage_db

from fp16 import CLASS_NAMES, NAN, classify, exact_tie

RESULT_BINS = [f"{s}{c}" for c in CLASS_NAMES[:NAN] for s in "+-"] + ["NaN"]
TIE_BINS = ["tie rounded up", "tie rounded down"]


@CoverPoint("fp16_mul.sweep.result", xf=lambda r, t: r, bins=RESULT_BINS)
@CoverPoint("fp16_mul.sweep.tie", xf=lambda r, t: t, bins=TIE_BINS)
def _sample(result, tie):
    pass


def sample_results(a, b, p):
    """One sample per pair, then coverage.yml in the run folder."""
    cls = classify(p)
    sign = p.astype(np.int64) >> 15
    names = np.where(cls == NAN, "NaN",
                     np.char.add(np.where(sign == 1, "-", "+"),
                                 np.asarray(CLASS_NAMES)[np.minimum(cls, NAN)]))
    tie, odd_below = exact_tie(a, b)
    ties = np.where(tie, np.where(odd_below, TIE_BINS[0], TIE_BINS[1]), "")
    for r, t in zip(names.tolist(), ties.tolist()):
        _sample(r, t)
    coverage_db.export_to_yaml(os.path.join(os.environ.get("OPENDV_RUN_DIR", "."),
                                            "coverage.yml"))
