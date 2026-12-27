"""The directed VER-2 kernels of #119: one or more per instruction, small
vector kernels, kernels that hit the masked differences, NaN kernels, and
kernels the translator must exclude. Owner: DV.

Each kernel is written in the guide's assembler syntax and encoded in
ANEMOS's layout by the probes' encoder (anemos_util.kernel). Its data come
from the seed: every register entry loaded with finite values
(anemos_util.regs_all), then the entries and bank columns a kernel names
given the classes it needs (`special`: every FP16 class, NaNs and
infinities of both signs, -0, subnormals; `nonan`: the same without NaNs
and infinities, for the operands of MUL, MAD and MAC, which ANEMOS doesn't
finish with a NaN, probe D4).

`KERNELS[name] = Directed(group, build, expect, masks)`:
- `build(rng)` returns the Kernel;
- `expect`: "agree", or the exclusion reason key the kernel must get;
- `masks(k)`, for the masked group: the lane marks each bank write must
  carry, in order, derived here from the kernel's data by the rows of the
  VER-2 table, not by masks.py.

The timing of each kernel keeps ANEMOS's own distances (theory of
operation, "ANEMOS's timing, compared"), so that only the kernels meant to
be excluded are.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

import numpy as np

import anemos_translate as at
from anemos_util import kernel, regs_all
from model_util import nprng, rand_fp16

ROWS, COLS = 1 << at.ANEMOS_ROW_BITS, 1 << at.COL_BITS
NEG_NANS = (0xFC01, 0xFE00, 0xFFFF, 0xFD55)


# --- data ----------------------------------------------------------------------------
def special(rng, n=16):
    """Every FP16 class, both signs (model_util.rand_fp16), with a -0, an
    Inf and a NaN of each sign in random lanes."""
    v = [int(x) for x in rand_fp16(nprng(rng), n)]
    for x in (0x8000, 0x7C00, 0xFC00, 0x7E00, 0xFE01):
        v[rng.randrange(n)] = x
    return v


def nonan(rng, n=16):
    """Like special, without NaNs and infinities."""
    g = nprng(rng)
    out = []
    while len(out) < n:
        x = int(rand_fp16(g, 1)[0])
        if (x & 0x7C00) != 0x7C00:
            out.append(x)
    return out


def relu_in(rng, n=16):
    """ReLU inputs: special, with negative NaNs (the masked patterns), -0,
    a negative number and a positive NaN, each in its own lane."""
    v = special(rng, n)
    lanes = rng.sample(range(n), 7)
    for l, x in zip(lanes, NEG_NANS + (0x8000, 0xBC00, 0x7C01)):
        v[l] = x
    return v


def scalar(gen, rng):
    return gen(rng, 1)[0]


def _cmds(k):
    """ANEMOS's non-JUMP commands of `k`, from a first translation: (steps,
    base words, addresses count). None if the kernel stops before its run."""
    tr = at.translate(k, random.Random(0))
    if tr.anemos is None:
        return None
    return [s for s in tr.anemos if s.kind != "jump"], tr.base_words


def placed(k, rng, gen=None, fixed=None):
    """`k` with one random (row, column) per non-JUMP command, the commands
    in `fixed` ({command number: (row, col)}) at theirs, and every column a
    command reads filled by `gen(rng)` (None: left to the translator's
    finite fill)."""
    c = _cmds(k)
    if c is None:
        return k
    steps, base = c
    addrs = [(rng.randrange(ROWS), rng.randrange(COLS)) for _ in steps]
    for i, a in (fixed or {}).items():
        addrs[i] = a
    bank = dict(k.bank)
    if gen is not None:
        for s, (row, col) in zip(steps, addrs):
            a = at.access(base[s.pc]) if s.kind == "exec" else None
            if a and a.bank_read is not None and (a.bank_read, row, col) not in bank:
                bank[(a.bank_read, row, col)] = gen(rng)
    return at.Kernel(k.name, k.words, k.regs, bank, addrs)


def mk(name, lines, rng, regs=None, gen=None, fixed=None, **kw):
    """A kernel: every entry loaded with finite values, `regs` over them."""
    r = regs_all(rng)
    r.update(regs or {})
    return placed(kernel(name, lines, regs=r, **kw), rng, gen, fixed)


@dataclass
class Directed:
    group: str                         # instr, vector, masked, nan, excluded
    build: Callable
    expect: str = "agree"              # or the exclusion reason key
    masks: Callable | None = None      # masked group: the expected marks per bank write


KERNELS: dict[str, Directed] = {}


def directed(group, expect="agree", masks=None):
    def deco(f):
        KERNELS[f.__name__] = Directed(group, f, expect, masks)
        return f
    return deco


# --- one per instruction -------------------------------------------------------------
@directed("instr")
def mov_grf_grf(rng):
    """MOV GRF -> GRF, all four file pairs, every class copied bit for bit."""
    regs = {(f, i): special(rng) for f, i in (("GRF_A", 1), ("GRF_A", 4), ("GRF_B", 4), ("GRF_B", 5))}
    return mk("mov_grf_grf", ["MOV GRF_B[3], GRF_A[1]", "MOV GRF_A[2], GRF_B[4]", "MOV GRF_A[6], GRF_A[4]",
                              "MOV GRF_B[7], GRF_B[5]", "MOV ODD_BANK, GRF_B[3]", "MOV EVEN_BANK, GRF_A[2]",
                              "MOV EVEN_BANK, GRF_A[6]", "MOV ODD_BANK, GRF_B[7]", "EXIT"], rng, regs)


@directed("instr")
def mov_grf_srf(rng):
    """MOV GRF -> SRF (lane 0, [TOP-ISA-29]) and SRF -> GRF (broadcast).
    Lane 0 is never a NaN: a NaN in an SRF stops ANEMOS (the nan group)."""
    regs = {("GRF_A", 1): special(rng), ("GRF_B", 0): special(rng)}
    for e in regs.values():
        e[0] = scalar(nonan, rng)
    return mk("mov_grf_srf", ["MOV SRF_M[2], GRF_A[1]", "MOV SRF_A[5], GRF_B[0]", "MOV GRF_A[3], SRF_M[2]",
                              "MOV GRF_B[6], SRF_A[5]", "MOV EVEN_BANK, GRF_A[3]", "MOV ODD_BANK, GRF_B[6]",
                              "EXIT"], rng, regs)


@directed("instr")
def mov_srf_srf(rng):
    """MOV SRF -> SRF both ways, then out through a GRF (no NaN: the nan group)."""
    regs = {("SRF_M", 3): scalar(nonan, rng), ("SRF_A", 2): 0x8000}
    return mk("mov_srf_srf", ["MOV SRF_A[1], SRF_M[3]", "MOV SRF_M[4], SRF_A[2]", "MOV GRF_A[0], SRF_A[1]",
                              "MOV GRF_B[1], SRF_M[4]", "MOV EVEN_BANK, GRF_A[0]", "MOV ODD_BANK, GRF_B[1]",
                              "EXIT"], rng, regs)


@directed("instr")
def mov_bank(rng):
    """MOV bank -> GRF (load) and GRF -> bank (store), both banks."""
    return mk("mov_bank", ["MOV GRF_A[0], EVEN_BANK", "MOV GRF_B[1], ODD_BANK", "NOP 1",
                           "MOV EVEN_BANK, GRF_A[0]", "MOV ODD_BANK, GRF_B[1]", "EXIT"], rng, gen=special)


@directed("instr")
def add_reg(rng):
    """ADD with register sources, every class (a NaN in a GRF operand of
    ADD finishes on ANEMOS, D4): NaN results compared as a class."""
    regs = {("GRF_A", 0): special(rng), ("GRF_B", 1): special(rng), ("GRF_B", 2): special(rng)}
    return mk("add_reg", ["ADD GRF_A[2], GRF_A[0], GRF_B[1]", "ADD GRF_B[3], GRF_B[2], GRF_A[0]", "NOP 1",
                          "MOV EVEN_BANK, GRF_A[2]", "MOV ODD_BANK, GRF_B[3]", "EXIT"], rng, regs)


@directed("instr")
def add_bank(rng):
    """ADD with a bank operand, as src0 and as src1."""
    regs = {("GRF_A", 1): special(rng), ("GRF_B", 0): special(rng)}
    return mk("add_bank", ["ADD GRF_B[2], EVEN_BANK, GRF_A[1]", "NOP 1", "ADD GRF_A[3], GRF_B[0], ODD_BANK",
                           "NOP 2", "MOV ODD_BANK, GRF_B[2]", "MOV EVEN_BANK, GRF_A[3]", "EXIT"], rng, regs,
              gen=special)


@directed("instr")
def add_srf(rng):
    """ADD with an SRF_A operand (finite: a NaN there doesn't finish), broadcast."""
    regs = {("GRF_B", 1): special(rng), ("SRF_A", 3): scalar(nonan, rng)}
    return mk("add_srf", ["ADD GRF_A[2], GRF_B[1], SRF_A[3]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
              rng, regs)


@directed("instr")
def mul_reg(rng):
    """MUL with register sources, no NaN or Inf (D4); overflow and
    underflow from the classes."""
    regs = {("GRF_A", 0): nonan(rng), ("GRF_B", 1): nonan(rng)}
    return mk("mul_reg", ["MUL GRF_A[2], GRF_A[0], GRF_B[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
              rng, regs)


@directed("instr")
def mul_bank_srf(rng):
    """MUL with a bank operand and an SRF_M operand (broadcast)."""
    regs = {("SRF_M", 1): scalar(nonan, rng), ("GRF_A", 4): nonan(rng)}
    return mk("mul_bank_srf", ["MUL GRF_B[2], EVEN_BANK, SRF_M[1]", "NOP 1", "MUL GRF_A[5], GRF_A[4], ODD_BANK",
                               "NOP 2", "MOV ODD_BANK, GRF_B[2]", "MOV EVEN_BANK, GRF_A[5]", "EXIT"], rng, regs,
              gen=nonan)


@directed("instr")
def mad_reg(rng):
    """MAD with register sources: round(round(a x b) + SRF_A) ([TOP-FP-3])."""
    regs = {("GRF_A", 0): nonan(rng), ("GRF_B", 1): nonan(rng), ("SRF_A", 1): scalar(nonan, rng)}
    return mk("mad_reg", ["MAD GRF_A[2], GRF_A[0], GRF_B[1], SRF_A[1]", "NOP 2", "MOV EVEN_BANK, GRF_A[2]",
                          "EXIT"], rng, regs)


@directed("instr")
def mad_bank(rng):
    """MAD with a bank operand, and with an SRF_M multiplier."""
    regs = {("SRF_M", 2): scalar(nonan, rng), ("SRF_A", 2): scalar(nonan, rng), ("GRF_A", 0): nonan(rng)}
    return mk("mad_bank", ["MAD GRF_B[2], EVEN_BANK, SRF_M[2], SRF_A[2]", "NOP 1",
                           "MAD GRF_A[1], GRF_A[0], ODD_BANK, SRF_A[2]", "NOP 3", "MOV ODD_BANK, GRF_B[2]",
                           "MOV EVEN_BANK, GRF_A[1]", "EXIT"], rng, regs, gen=nonan)


@directed("instr")
def mac_reg(rng):
    """MAC with register sources onto GRF_B[DST#] ([TOP-ISA-21])."""
    regs = {("GRF_A", 0): nonan(rng), ("GRF_A", 1): nonan(rng), ("GRF_B", 0): nonan(rng)}
    return mk("mac_reg", ["MAC GRF_B[0], GRF_A[0], GRF_A[1]", "NOP 2", "MOV ODD_BANK, GRF_B[0]", "EXIT"],
              rng, regs)


@directed("instr")
def mac_bank(rng):
    """MAC with a bank operand and SRF_M, two MACs two commands apart."""
    regs = {("SRF_M", 2): scalar(nonan, rng), ("GRF_B", 1): nonan(rng)}
    return mk("mac_bank", ["MAC GRF_B[1], EVEN_BANK, SRF_M[2]", "NOP 1", "MAC GRF_B[1], ODD_BANK, SRF_M[2]",
                           "NOP 3", "MOV ODD_BANK, GRF_B[1]", "EXIT"], rng, regs, gen=nonan)


@directed("instr")
def nop(rng):
    """NOP n: n commands in ANEMOS, n slots in bankside ([TOP-ISA-12])."""
    return mk("nop", ["MOV EVEN_BANK, GRF_A[0]", "NOP 7", "MOV EVEN_BANK, GRF_A[1]", "NOP 1",
                      "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng)


@directed("instr")
def jump(rng):
    """A loop of three passes ([TOP-ISA-3]): ANEMOS spends a command on
    each JUMP fetch, bankside none ([TOP-ISA-4])."""
    return mk("jump", ["MOV EVEN_BANK, GRF_A[0]", "MOV ODD_BANK, GRF_B[0]", "JUMP -2, 3", "EXIT"], rng)


@directed("instr")
def exit_(rng):
    """EXIT ends the run: the store after it never runs ([TOP-ISA-5])."""
    return mk("exit_", ["MOV EVEN_BANK, GRF_A[0]", "EXIT", "MOV EVEN_BANK, GRF_A[1]"], rng)


@directed("instr")
def neg_zero(rng):
    """-0 kept by bankside, written as +0 by ANEMOS's model (D2, D27):
    compared as equal. -0 from a copy and from ADD (-0 + -0)."""
    z = [0x8000] * 8 + [0x0000] * 8
    regs = {("GRF_A", 0): z, ("GRF_A", 1): [0x8000] * 16}
    return mk("neg_zero", ["MOV EVEN_BANK, GRF_A[0]", "ADD GRF_B[0], GRF_A[1], GRF_A[1]", "NOP 1",
                           "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, regs)


@directed("instr")
def inf_nan_add(rng):
    """Inf - Inf (0x7E00 against half's 0x7FFF) and NaN operands of ADD:
    NaN as a class ([TOP-FP-6])."""
    regs = {("GRF_A", 0): [0x7C00] * 8 + [0x7E00, 0xFE00, 0x7C01, 0xFC01] + [0x3C00] * 4,
            ("GRF_A", 1): [0xFC00] * 8 + [0x3C00] * 4 + [0x7E01, 0xFE02, 0x7D00, 0xFFFF]}
    return mk("inf_nan_add", ["ADD GRF_A[2], GRF_A[0], GRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
              rng, regs)


# --- small vector kernels ---------------------------------------------------------------
@directed("vector")
def vadd(rng):
    """c = a + b over 4 columns: a from the even bank, b from the odd bank."""
    return mk("vadd", ["MOV GRF_A[0], EVEN_BANK", "NOP 1", "ADD GRF_B[0], GRF_A[0], ODD_BANK", "NOP 2",
                       "MOV ODD_BANK, GRF_B[0]", "JUMP -5, 4", "EXIT"], rng, gen=special)


@directed("vector")
def vmul(rng):
    """c = a x b over 4 columns (no NaN or Inf: D4)."""
    return mk("vmul", ["MOV GRF_A[0], EVEN_BANK", "NOP 1", "MUL GRF_B[0], GRF_A[0], ODD_BANK", "NOP 2",
                       "MOV ODD_BANK, GRF_B[0]", "JUMP -5, 4", "EXIT"], rng, gen=nonan)


@directed("vector")
def vrelu(rng):
    """ReLU over 4 columns, in place in the guide's form; the data have no
    negative NaN, so nothing is masked (the masked group has them)."""
    def gen(r):
        return [x if not (0xFC01 <= x) else 0x7E00 for x in special(r)]
    return mk("vrelu", ["MOV(RELU) GRF_A[0], EVEN_BANK", "NOP 1", "MOV EVEN_BANK, GRF_A[0]", "JUMP -3, 4",
                        "EXIT"], rng, gen=gen)


@directed("vector")
def gemv(rng):
    """A GEMV partial sum: y += W[:, k] x x[k] for 4 columns k, x[k] in SRF_M[k]."""
    regs = {("SRF_M", k): scalar(lambda r, n: [at._random_lanes(r)[0]], rng) for k in range(4)}
    regs[("GRF_B", 0)] = [0] * 16
    lines = []
    for k in range(4):
        lines += [f"MAC GRF_B[0], EVEN_BANK, SRF_M[{k}]", "NOP 1"]
    return mk("gemv", lines[:-1] + ["NOP 3", "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, regs)


@directed("vector")
def scale_bias(rng):
    """y = a x s + t over 3 columns (MAD, SRF_M scale, SRF_A bias)."""
    regs = {("SRF_M", 0): scalar(nonan, rng), ("SRF_A", 0): scalar(nonan, rng)}
    return mk("scale_bias", ["MAD GRF_A[1], EVEN_BANK, SRF_M[0], SRF_A[0]", "NOP 3", "MOV EVEN_BANK, GRF_A[1]",
                             "JUMP -3, 3", "EXIT"], rng, regs, gen=nonan)


# --- the masked differences ---------------------------------------------------------------
def _grf_relu(x):
    return sum(1 << l for l, v in enumerate(x) if 0xFC01 <= v <= 0xFFFF)


def _sign(x):
    return sum(1 << l for l, v in enumerate(x) if v & 0x8000)


def _m_relu_grf(k):
    a, b, s = k.regs[("GRF_A", 1)], k.bank[_first_col(k)], k.regs[("SRF_M", 3)]
    return [_grf_relu(a), _grf_relu(b), 0xFFFF if 0xFC01 <= s else 0]


def _first_col(k):
    return next(iter(k.bank))


@directed("masked", masks=_m_relu_grf)
def relu_grf(rng):
    """MOV(RELU) into a GRF from a GRF, the bank and an SRF: the lanes whose
    input is 0xFC01 to 0xFFFF are marked; -0 isn't ([TOP-FP-8] row). The
    SRF holds a negative number or -0, never a NaN (that stops ANEMOS, the
    nan group), so the SRF path marks nothing."""
    regs = {("GRF_A", 1): relu_in(rng), ("SRF_M", 3): rng.choice([0x8000, 0xC100, 0x8001])}
    return mk("relu_grf", ["MOV(RELU) GRF_A[2], EVEN_BANK", "MOV(RELU) GRF_B[0], GRF_A[1]",
                           "MOV(RELU) GRF_A[3], SRF_M[3]", "MOV ODD_BANK, GRF_B[0]", "MOV EVEN_BANK, GRF_A[2]",
                           "MOV EVEN_BANK, GRF_A[3]", "EXIT"], rng, regs, gen=relu_in)


def _m_relu_srf(k):
    a = k.regs[("GRF_A", 1)]
    return [0xFFFF if a[0] & 0x8000 else 0, 0xFFFF if k.regs[("SRF_M", 2)] & 0x8000 else 0]


@directed("masked", masks=_m_relu_srf)
def relu_srf(rng):
    """MOV(RELU) into an SRF ([TOP-ISA-30]: ANEMOS ignores R): GRF -> SRF
    marks by lane 0's sign, SRF -> SRF by the value's; the broadcast out
    marks all 16 lanes."""
    a = relu_in(rng)
    a[0] = rng.choice([0xBC00, 0xC500, 0x8001])          # a negative number in lane 0
    regs = {("GRF_A", 1): a, ("SRF_M", 2): rng.choice([0xC000, 0x3C00])}
    return mk("relu_srf", ["MOV(RELU) SRF_A[0], GRF_A[1]", "MOV(RELU) SRF_M[1], SRF_M[2]",
                           "MOV GRF_B[0], SRF_A[0]", "MOV GRF_B[1], SRF_M[1]", "MOV ODD_BANK, GRF_B[0]",
                           "MOV ODD_BANK, GRF_B[1]", "EXIT"], rng, regs)


def _m_relu_bank(k):
    return [_sign(k.regs[("GRF_A", 0)])]


@directed("masked", masks=_m_relu_bank)
def relu_bank(rng):
    """MOV(RELU) into a bank ([TOP-ISA-30]): every lane with the sign bit set."""
    return mk("relu_bank", ["MOV(RELU) EVEN_BANK, GRF_A[0]", "EXIT"], rng, {("GRF_A", 0): relu_in(rng)})


def _m_travel(k):
    a = _grf_relu(k.bank[_first_col(k)])
    return [a]


@directed("masked", masks=_m_travel)
def mask_add(rng):
    """A marked lane through ADD marks the result lane (ANEMOS: NaN + x,
    bankside 0 + x)."""
    return mk("mask_add", ["MOV(RELU) GRF_A[0], EVEN_BANK", "NOP 1", "ADD GRF_B[0], GRF_A[0], GRF_A[1]",
                           "NOP 1", "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, gen=relu_in)


def _m_bcast(k):
    return [0xFFFF]


@directed("masked", masks=_m_bcast)
def mask_srf_add(rng):
    """A marked SRF_A entry broadcast into ADD marks all 16 lanes."""
    a = list(at._random_lanes(rng))
    a[0] = 0xC200
    return mk("mask_srf_add", ["MOV(RELU) SRF_A[0], GRF_A[0]", "ADD GRF_B[0], GRF_A[1], SRF_A[0]", "NOP 1",
                               "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, {("GRF_A", 0): a})


@directed("masked", masks=_m_bcast)
def mask_mad_addend(rng):
    """A marked SRF_A entry as MAD's addend marks all 16 lanes."""
    a = list(at._random_lanes(rng))
    a[0] = 0xB800
    return mk("mask_mad_addend", ["MOV(RELU) SRF_A[2], GRF_A[0]", "MAD GRF_A[3], GRF_A[1], GRF_A[2], SRF_A[2]",
                                  "NOP 2", "MOV EVEN_BANK, GRF_A[3]", "EXIT"], rng, {("GRF_A", 0): a})


def _m_mac(k):
    return [_grf_relu(k.regs[("GRF_A", 0)])]


@directed("masked", masks=_m_mac)
def mask_mac_acc(rng):
    """A marked accumulator lane marks MAC's result lane (a NaN
    accumulator finishes on ANEMOS, D4)."""
    return mk("mask_mac_acc", ["MOV(RELU) GRF_B[0], GRF_A[0]", "MAC GRF_B[0], EVEN_BANK, SRF_M[0]", "NOP 3",
                               "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, {("GRF_A", 0): relu_in(rng)})


def _m_round(k):
    m = _sign(k.regs[("GRF_A", 0)])
    return [m, m]


@directed("masked", masks=_m_round)
def mask_bank_roundtrip(rng):
    """A bank store keeps the marks with the column, and a load brings them
    back: MOV(RELU) into the bank, read back 4 commands later, ADD, store."""
    a = (rng.randrange(ROWS), rng.randrange(COLS))
    x = relu_in(rng)
    for l, v in enumerate(x):
        if 0xFC01 <= v or (v & 0x7C00) == 0x7C00:
            x[l] = 0xC400                                   # no NaN or Inf: the ADD's result stays a number
    return mk("mask_bank_roundtrip", ["MOV(RELU) EVEN_BANK, GRF_A[0]", "NOP 3", "MOV GRF_A[1], EVEN_BANK",
                                      "NOP 1", "ADD GRF_B[0], GRF_A[1], GRF_A[2]", "NOP 1",
                                      "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, {("GRF_A", 0): x},
              fixed={0: a, 4: a})


# --- NaNs into MUL, MAD, ADD's SRF_A: no ANEMOS result (D4) ------------------------------------
@directed("nan", expect="nan-timeout")
def nan_mul(rng):
    """A NaN in a GRF operand of MUL."""
    v = nonan(rng)
    v[rng.randrange(16)] = 0x7E00
    return mk("nan_mul", ["MUL GRF_A[2], GRF_A[0], GRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
              rng, {("GRF_A", 0): v})


@directed("nan", expect="nan-timeout")
def nan_add_srfa(rng):
    """A NaN in the SRF_A operand of ADD."""
    return mk("nan_add_srfa", ["ADD GRF_A[2], GRF_A[0], SRF_A[1]", "NOP 1", "MOV EVEN_BANK, GRF_A[2]", "EXIT"],
              rng, {("SRF_A", 1): 0x7E00})


@directed("nan", expect="nan-timeout")
def nan_mad_addend(rng):
    """A NaN SRF_A addend of MAD, with a bank operand."""
    return mk("nan_mad_addend", ["MAD GRF_A[2], EVEN_BANK, GRF_A[1], SRF_A[1]", "NOP 3",
                                 "MOV EVEN_BANK, GRF_A[2]", "EXIT"], rng, {("SRF_A", 1): 0xFE00})


@directed("nan", expect="nan-timeout")
def nan_masked_mul(rng):
    """A marked lane into MUL: the model has +0 there (its ReLU), ANEMOS the
    negative NaN its ReLU keeps, and doesn't finish. The column's only NaNs
    are negative, so the model sees no NaN, only the marked lanes."""
    def gen(r):
        return [0x3C00 if (x & 0x7C00) == 0x7C00 and x < 0xFC01 else x for x in relu_in(r)]
    return mk("nan_masked_mul", ["MOV(RELU) GRF_A[0], EVEN_BANK", "NOP 1", "MUL GRF_B[0], GRF_A[0], GRF_A[1]",
                                 "NOP 1", "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng, gen=gen)


@directed("nan", expect="nan-timeout")
def nan_srf_mov(rng):
    """A NaN read from an SRF by a MOV (#119's runs: ANEMOS doesn't finish)."""
    return mk("nan_srf_mov", ["MOV GRF_A[2], SRF_A[3]", "MOV EVEN_BANK, GRF_A[2]", "EXIT"], rng,
              {("SRF_A", 3): 0x7E00})


@directed("nan", expect="nan-timeout")
def nan_srfm0(rng):
    """SRF_M[0] holding a NaN, never read (#119's runs: ANEMOS doesn't finish)."""
    return mk("nan_srfm0", ["MOV EVEN_BANK, GRF_A[0]", "EXIT"], rng, {("SRF_M", 0): 0xFE00})


# --- kernels the translator must exclude ------------------------------------------------------
@directed("excluded", expect="fill")
def x_fill(rng):
    return mk("x_fill", ["FILL GRF_A[0], EVEN_BANK", "NOP 1", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], rng)


@directed("excluded", expect="nop0")
def x_nop0(rng):
    return mk("x_nop0", ["MOV EVEN_BANK, GRF_A[0]", "NOP 0", "EXIT"], rng)


@directed("excluded", expect="early-read")
def x_macmac(rng):
    """Back-to-back MACs into one accumulator (the second reads it in the
    cycle the first's write lands)."""
    return mk("x_macmac", ["MAC GRF_B[0], EVEN_BANK, SRF_M[0]", "MAC GRF_B[0], EVEN_BANK, SRF_M[1]", "NOP 3",
                           "MOV ODD_BANK, GRF_B[0]", "EXIT"], rng)


@directed("excluded", expect="late-read")
def x_mad_late(rng):
    return mk("x_mad_late", ["MAD GRF_A[0], EVEN_BANK, GRF_A[1], SRF_A[1]", "MOV SRF_A[1], GRF_B[2]", "NOP 3",
                             "MOV EVEN_BANK, GRF_A[0]", "EXIT"], rng)


@directed("excluded", expect="mad-bank-grfb")
def x_mad_bank_grfb(rng):
    return mk("x_mad_bank_grfb", ["MAD GRF_A[0], EVEN_BANK, GRF_B[3], SRF_A[3]", "NOP 3",
                                  "MOV EVEN_BANK, GRF_A[0]", "EXIT"], rng)


@directed("excluded", expect="index>7")
def x_index(rng):
    return mk("x_index", ["MOV GRF_A[1], GRF_A[9]", "MOV EVEN_BANK, GRF_A[1]", "EXIT"], rng)


@directed("excluded", expect="jump-imm1-0")
def x_jump0(rng):
    return mk("x_jump0", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 0", "EXIT"], rng)


@directed("excluded", expect="shared-port")
def x_shared_port(rng):
    return mk("x_shared_port", ["MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "MOV GRF_A[5], SRF_M[1]", "NOP 2",
                                "MOV EVEN_BANK, GRF_A[0]", "EXIT"], rng)


def by_group(group):
    return [n for n, d in KERNELS.items() if d.group == group]
