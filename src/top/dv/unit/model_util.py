"""Helpers for the model's unit tests. Owner: DV.

Test-side code, written from the spec: packing lanes ([TOP-ISA-29]: lane l
is bits 16l + 15 to 16l), random FP16 operands weighted to the classes, and
a bench that runs a program through the harness (`Model.step`, the v1
bank). Nothing here computes an expected result: that is np_oracle.py and
each test's own lane routing. It imports nothing from the model but the
harness and the assembler (for stimulus).
"""
import numpy as np

import asm
from harness import Harness

LANES = 16
FILE_SEL = {"GRF_A": 0, "GRF_B": 1, "SRF_M": 2, "SRF_A": 3, "CRF": 7}   # [TOP-IF-9]
BANK_SEL = {"EVEN_BANK": 0, "ODD_BANK": 1}                             # [TOP-IF-2]


def pack(x):
    x = [int(v) & 0xFFFF for v in x]
    assert len(x) == LANES
    return sum(v << (16 * l) for l, v in enumerate(x))


def unpack(v):
    return np.array([(int(v) >> (16 * l)) & 0xFFFF for l in range(LANES)], dtype=np.uint16)


def nprng(rng):
    """A NumPy generator from the test's seeded random.Random."""
    return np.random.default_rng(rng.getrandbits(64))


# FP16 classes by their bits: (exponent, significand) ranges.
_CLASSES = [
    lambda g: 0,                                          # zero
    lambda g: int(g.integers(1, 0x400)),                  # subnormal
    lambda g: int(g.integers(0x400, 0x7C00)),             # normal
    lambda g: int(g.integers(0x3800, 0x4400)),            # normal near 1 (ties, cancellations)
    lambda g: 0x7C00,                                     # Inf
    lambda g: int(g.integers(0x7C01, 0x8000)),            # NaN
    lambda g: int(g.choice([0x0001, 0x03FF, 0x0400, 0x7BFF])),   # class edges
]
_WEIGHTS = np.array([1, 2, 6, 6, 1, 1, 1], dtype=float)


def rand_fp16(g, n=LANES, distinct=True):
    """n patterns weighted to the FP16 classes, either sign; distinct if
    asked (so a wrong lane or a missing broadcast shows)."""
    out = []
    p = _WEIGHTS / _WEIGHTS.sum()
    while len(out) < n:
        v = _CLASSES[int(g.choice(len(_CLASSES), p=p))](g) | (int(g.integers(2)) << 15)
        if not distinct or v not in out:
            out.append(v)
    return np.array(out, dtype=np.uint16)


def rand_vec(g):
    return pack(rand_fp16(g))


def rand_scalar(g):
    return int(rand_fp16(g, 1)[0])


class Bench:
    """One harness with a program, loaded registers and bank columns."""

    def __init__(self, text=None, words=None, allow=()):
        self.h = Harness()
        if text is not None:
            words = asm.assemble(text, allow=allow).words
        self.words = list(words or [])
        if self.words:
            self.h.program(self.words)

    def load(self, f, idx, value):
        self.h.load(FILE_SEL[f], idx, value)

    def bank(self, name, row, col, value):
        self.h.bank.preload(BANK_SEL.get(name, name), row, col, value)

    def column(self, name, row, col):
        return self.h.bank.column(BANK_SEL.get(name, name), row, col)

    def run(self, triggers, **kw):
        return self.h.run(triggers, **kw)

    def read(self, f, idx):
        return self.h.read(FILE_SEL[f], idx)

    @property
    def reports(self):
        return self.h.reports

    def err_illegal(self):
        return self.h.step().err_illegal


def operand_text(name, idx):
    return name if name in BANK_SEL else f"{name}[{idx}]"
