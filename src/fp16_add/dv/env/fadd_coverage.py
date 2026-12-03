"""Functional coverage of fp16_add's random sweep. Owner: DV.

Totals across runs belong in coverage bins (the sim skill): `regress` adds
the hits of every passing run. `sample_results` counts each checked pair of
the sweep (testplan, "Coverage bins") by:

- the result's class and sign;
- exact ties, rounded up (away from zero) or down;
- effective addition or subtraction (both operands finite: signs equal or not);
- the alignment distance d = |F_a - F_b| (0 .. 13, and 14 or more);
- an inexact float32 sum (where NumPy rounds twice);

and writes coverage.yml in the run folder (the file the target's
opendv.yaml names).
"""
import os

import numpy as np
from cocotb_coverage.coverage import CoverPoint, coverage_db

from fadd import CLASS_NAMES, NAN, alignment, classify, f32_inexact, fields, model

RESULT_BINS = [f"{s}{c}" for c in CLASS_NAMES[:NAN] for s in "+-"] + ["NaN"]
TIE_BINS = ["tie rounded up", "tie rounded down"]
OP_BINS = ["effective addition", "effective subtraction"]
D_BINS = [f"d={d}" for d in range(14)] + ["d>=14"]
F32_BINS = ["inexact float32 sum"]


@CoverPoint("fp16_add.sweep.result", xf=lambda r, t, o, d, f: r, bins=RESULT_BINS)
@CoverPoint("fp16_add.sweep.tie", xf=lambda r, t, o, d, f: t, bins=TIE_BINS)
@CoverPoint("fp16_add.sweep.operation", xf=lambda r, t, o, d, f: o, bins=OP_BINS)
@CoverPoint("fp16_add.sweep.alignment", xf=lambda r, t, o, d, f: d, bins=D_BINS)
@CoverPoint("fp16_add.sweep.float32", xf=lambda r, t, o, d, f: f, bins=F32_BINS)
def _sample(result, tie, op, d, f32):
    pass


def bin_names(a, b, s):
    """The five bin names of each pair ("" where a pair has none)."""
    cls = classify(s)
    sign = s.astype(np.int64) >> 15
    result = np.where(cls == NAN, "NaN",
                      np.char.add(np.where(sign == 1, "-", "+"),
                                  np.asarray(CLASS_NAMES)[np.minimum(cls, NAN)]))
    r = model(a, b)
    tie = np.where(r.tie, np.where(r.up, TIE_BINS[0], TIE_BINS[1]), "")
    d = alignment(a, b)
    sa, _, _ = fields(a)
    sb, _, _ = fields(b)
    op = np.where(d < 0, "", np.where(sa == sb, OP_BINS[0], OP_BINS[1]))
    dname = np.where(d < 0, "", np.where(d >= 14, "d>=14",
                                         np.char.add("d=", np.minimum(d, 13).astype(str))))
    f32 = np.where(f32_inexact(a, b), F32_BINS[0], "")
    return result, tie, op, dname, f32


def sample_results(a, b, s):
    """One sample per pair, then coverage.yml in the run folder."""
    for row in zip(*(x.tolist() for x in bin_names(a, b, s))):
        _sample(*row)
    coverage_db.export_to_yaml(os.path.join(os.environ.get("OPENDV_RUN_DIR", "."),
                                            "coverage.yml"))
