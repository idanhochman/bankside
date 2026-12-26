#!/usr/bin/env python3
"""ANEMOS probes for the intended-differences table (#116).

One probe per row of the intended-differences table of [VER-2]
(src/top/dv/README.md, "ANEMOS kernel translation (VER-2)") and of the
programmer's guide ("Differences from ANEMOS"), plus the guide's "Same in
both" list. Each probe runs a small kernel on the local ANEMOS build and
checks what ANEMOS does against what the spec says ANEMOS does (the guide's
ANEMOS column and the ANEMOS sentences next to each rule). A check that
disagrees is a finding against the spec, not a failure to tune away: it is
filed as a spec gap and stays a DISAGREE here until the spec changes. The
expected values follow the spec as #117 settled it (#147).

  python3 -I src/top/dv/anemos/probes/run_probes.py               every probe
  python3 -I src/top/dv/anemos/probes/run_probes.py D5 D22        some probes
  python3 -I src/top/dv/anemos/probes/run_probes.py --break D5    D5 with every
        expected value made wrong on purpose: its checks must DISAGREE
  python3 -I src/top/dv/anemos/probes/run_probes.py --list        the probes

Needs the build of src/top/dv/anemos/fetch_build.sh (pim-cores, layout,
probe_tb). Exits 0 if every check agrees, 1 otherwise. Each probe's command
file, VCD and results are in src/top/dv/anemos/sim/run/probes/<probe>/. See
src/top/dv/doc/anemos_probes.md.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ctrl_model  # noqa: E402
from probe_lib import (BUILD, RUNS, Hang, Stream, f, fp16_op, h, lanes_hex, layout,  # noqa: E402
                       run, splat, word)

# GRF write-multiplexer select codes, as ANEMOS's VCD shows them
# (grfa_wr_from): only used to describe what was seen, never as an expectation.
MUX_NAME = {0: "host bus (MUX_EXT)", 1: "FPU", 2: "GRF_A", 3: "GRF_B", 4: "SRF",
            5: "even bank", 6: "odd bank"}


# --- checks -------------------------------------------------------------------------
def _perturb(v):
    """A deliberately wrong expected value, for --break."""
    if isinstance(v, bool):
        return not v
    if isinstance(v, int):
        return v ^ 1
    if isinstance(v, (list, tuple)) and v:
        return type(v)([_perturb(v[0]), *v[1:]])
    if isinstance(v, str):
        return v + " (broken on purpose)"
    return "broken on purpose"


def _show(v, n=12) -> str:
    if isinstance(v, list) and len(v) > n:
        return "[" + ", ".join(_show(x) for x in v[:n]) + f", ... ({len(v)} items)]"
    if isinstance(v, list):
        return "[" + ", ".join(_show(x) for x in v) + "]"
    if isinstance(v, tuple):
        return "(" + ", ".join(_show(x) for x in v) + ")"
    return str(v)


@dataclass
class Check:
    what: str
    spec: object          # what the spec says ANEMOS does
    seen: object          # what ANEMOS did
    source: str = ""      # where the spec says it
    unreachable: bool = False   # the spec's case can't be made to happen on ANEMOS

    @property
    def agree(self) -> bool:
        return self.spec == self.seen

    @property
    def verdict(self) -> str:
        return "agree" if self.agree else "UNREACHABLE" if self.unreachable else "DISAGREE"


@dataclass
class Ctx:
    brk: bool = False
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def check(self, what, spec, seen, source=""):
        self.checks.append(Check(what, _perturb(spec) if self.brk else spec, seen, source))

    def unreachable(self, what, spec, seen, source=""):
        """A case the spec describes that the probe shows can't happen on
        ANEMOS: recorded, not counted as a disagreement."""
        self.checks.append(Check(what, spec, seen, source, unreachable=True))

    def note(self, text):
        self.notes.append(text)


@dataclass
class Probe:
    pid: str
    rows: str             # the difference row(s), as named in the tables
    rule: str
    fn: object
    tool: str = "pim-cores"


PROBES: list[Probe] = []


def probe(pid, rows, rule, tool="pim-cores"):
    def deco(fn):
        PROBES.append(Probe(pid, rows, rule, fn, tool))
        return fn
    return deco


# --- helpers ------------------------------------------------------------------------
HANG_S = 10  # a run that takes longer than this is stopped (a normal one takes < 1 s)
GAP = 5     # cycles between commands in the data probes: longer than any
            # ANEMOS write latency, so no probe meets a hazard it isn't about


def ramp(scale=1.0, base=1.0):
    """16 exactly representable lanes: base, base + scale, ..."""
    return [h(base + scale * i) for i in range(16)]


def seq(s: Stream, steps: list[dict], gap: int = GAP) -> list[int]:
    """One PIM command per step, `gap` cycles apart. A step: {} (RD),
    {"load": lanes} (RD with bank data on the even bus, or the odd one with
    "odd": True), {"store": "even" | "odd"} (WR)."""
    cyc = []
    for st in steps:
        odd = st.get("odd") or st.get("store") == "odd"
        cyc.append(s.pim(bank=1 if odd else 0, load=st.get("load"), store="store" in st))
        s.idle(gap - 1)
    return cyc


def bus(r, c, bank="even"):
    return r.store_at(c, bank)


def ctrl_run(ctx: Ctx, name: str, prog: list[str], n_cmds: int, every: int = 1,
             src: str = "", show: int = 12):
    """A control probe: GRF_A[0] preloaded, the program in CRF[0..], then
    n_cmds commands, one every `every` cycles, each a WR to the even bank (so
    a store the decoder executes shows on the bus). Checks the (PC, word) at
    every command and the commands whose store executes against ctrl_model."""
    s = Stream()
    s.grf("GRF_A", 0, splat(h(1.0)))
    words = s.kernel(prog)
    s.idle(4)
    cyc = []
    for _ in range(n_cmds):
        cyc.append(s.pim(store=True))
        s.idle(every - 1)
    r = run(name, s)
    crf = dict(enumerate(words))
    steps, _ = ctrl_model.predict(crf, cyc)
    store_w = {w for w in words if w >> 28 == 4 and (w >> 25) & 7 == 4}
    seen_pc = [r.at(c)["PC"] for c in cyc]
    seen_st = [i + 1 for i, c in enumerate(cyc) if bus(r, c) is not None]
    exp_pc = [st.pc for st in steps]
    exp_st = [i + 1 for i, st in enumerate(steps) if st.executed and st.word in store_w]
    ctx.check("PC at each command", exp_pc, seen_pc, src)
    ctx.check("commands (1-based) whose store executes", exp_st, seen_st, src)
    ctx.note(f"program: " + "; ".join(f"PC{i} {t} (0x{w:08X})" for i, (t, w) in enumerate(zip(prog, words))))
    ctx.note(f"{n_cmds} commands, one every {every} cycle(s); PC at the commands: {_show(seen_pc, show)}; "
             f"stores at commands {_show(seen_st, show)}")
    return r, cyc, steps


# =====================================================================================
# Encoding
# =====================================================================================
@probe("D1", "Field layout", "programmer's guide, ANEMOS's layout")
def p_layout(ctx: Ctx):
    src = "guide, ANEMOS's layout"
    # The guide's worked words, as the probe's assembler writes them.
    for text, w in (("MUL GRF_B[3], GRF_A[1], SRF_M[4]", 0x92100C24),
                    ("MOV(RELU) GRF_A[3], EVEN_BANK", 0x41008C00),
                    ("JUMP -3, 7", 0x10001807)):
        ctx.check(f"`{text}` encodes as the guide's ANEMOS word", f"0x{w:08X}", f"0x{word(text):08X}", src)
    L = [h(v) for v in (1, -1, 2, -2, 3, -3, 0.5, -0.5, 4, -4, 1.5, -1.5, 6, -6, 8, -8)]
    L2 = [h(v) for v in (-9, 9, -10, 10, -11, 11, -12, 12, -13, 13, -14, 14, -15, 15, -16, 16)]
    relu = [0 if f(x) < 0 else x for x in L]
    s = Stream()
    s.grf("GRF_A", 3, splat(h(200.0)))
    s.grf("GRF_A", 4, splat(h(100.0)))
    s.grf("GRF_A", 1, splat(h(1.5)))
    s.srf("SRF_M", 4, h(2.0))
    prog = ["MOV(RELU) GRF_A[3], EVEN_BANK",     # PC0, ANEMOS's word
            "MOV EVEN_BANK, GRF_A[3]",           # PC1
            "0x41001300",                        # PC2, bankside's word for PC0's instruction
            "MOV EVEN_BANK, GRF_A[3]",           # PC3
            "MOV EVEN_BANK, GRF_A[4]",           # PC4
            "MUL GRF_B[3], GRF_A[1], SRF_M[4]",  # PC5
            "MOV ODD_BANK, GRF_B[3]",            # PC6
            "EXIT"]
    s.kernel(prog)
    c = seq(s, [{"load": L}, {"store": "even"}, {"load": L2}, {"store": "even"}, {"store": "even"},
                {}, {"store": "odd"}])
    r = run("D1", s)
    ctx.check("ANEMOS word 0x41008C00 (R at 15, DST# 3 at 14-10): GRF_A[3] <- ReLU(bank)",
              lanes_hex(relu), lanes_hex(bus(r, c[1])), src)
    ctx.check("bankside word 0x41001300 run on ANEMOS: GRF_A[3] keeps its value",
              lanes_hex(relu), lanes_hex(bus(r, c[3])), src)
    ctx.check("... and writes GRF_A[4] (ANEMOS reads DST# 4 from bits 14-10), without ReLU (bit 15 is 0)",
              lanes_hex(L2), lanes_hex(bus(r, c[4])), src)
    ctx.check("ANEMOS word 0x92100C24: GRF_B[3] <- GRF_A[1] x SRF_M[4] = 1.5 x 2",
              lanes_hex(splat(h(3.0))), lanes_hex(bus(r, c[6], "odd")), src)


# =====================================================================================
# FP16
# =====================================================================================
RELU_TABLE = {   # theory of operation, "ReLU compared", the "ANEMOS's bank write" column
    0x3C00: 0x3C00, 0xBC00: 0x0000, 0x0000: 0x0000, 0x8000: 0x0000, 0x8001: 0x0000,
    0x7C00: 0x7C00, 0xFC00: 0x0000, 0x7E00: 0x7E00, 0x7C01: 0x7C01, 0xFE00: 0xFE00,
    0xFC01: 0xFC01,
}
RELU_MORE = {    # five more inputs, by the "value < 0" column's rule ("value < 0" -> 0), none of them -0
    0xFFFF: 0xFFFF, 0x8400: 0x0000, 0x7BFF: 0x7BFF, 0xFBFF: 0x0000, 0x83FF: 0x0000,
}


@probe("D2", "ReLU of -0 and of NaNs with the sign bit set", "[TOP-FP-8]")
def p_relu(ctx: Ctx):
    src = "theory of operation, ReLU compared (\"ANEMOS's bank write\" column) and [TOP-FP-8]"
    table = {**RELU_TABLE, **RELU_MORE}
    ins = list(table)
    exp = [table[x] for x in ins]
    s = Stream()
    s.grf("GRF_A", 1, ins)
    s.kernel(["MOV(RELU) GRF_A[0], EVEN_BANK", "MOV EVEN_BANK, GRF_A[0]",
              "MOV(RELU) GRF_B[2], GRF_A[1]", "MOV ODD_BANK, GRF_B[2]", "EXIT"])
    c = seq(s, [{"load": ins}, {"store": "even"}, {}, {"store": "odd"}])
    r = run("D2", s)
    ctx.check("MOV(RELU) GRF_A[0], EVEN_BANK, lane by lane", lanes_hex(exp), lanes_hex(bus(r, c[1])), src)
    ctx.check("MOV(RELU) GRF_B[2], GRF_A[1], lane by lane", lanes_hex(exp), lanes_hex(bus(r, c[3], "odd")), src)
    ctx.note("inputs, lane 0 to 15: " + lanes_hex(ins))


@probe("D3", "MOV(RELU) into an SRF or a bank: ANEMOS ignores R", "[TOP-ISA-30]")
def p_relu_dst(ctx: Ctx):
    src = "guide, MOV worked cases (ANEMOS column)"
    g1 = [h(v) for v in (-1, 2, -3, 4, -5, 6, -7, 8, -9, 10, -11, 12, -13, 14, -15, 16)]
    s = Stream()
    s.grf("GRF_A", 1, g1)
    s.srf("SRF_M", 0, h(-2.0))
    s.kernel(["MOV(RELU) SRF_M[2], GRF_A[1]",   # PC0
              "MOV GRF_A[2], SRF_M[2]",         # PC1  SRF_M[2] broadcast
              "MOV EVEN_BANK, GRF_A[2]",        # PC2
              "MOV(RELU) GRF_B[0], SRF_M[0]",   # PC3
              "MOV ODD_BANK, GRF_B[0]",         # PC4
              "MOV(RELU) EVEN_BANK, GRF_A[1]",  # PC5
              "MOV SRF_A[3], GRF_A[1]",         # PC6  R = 0
              "MOV GRF_A[3], SRF_A[3]",         # PC7
              "MOV EVEN_BANK, GRF_A[3]",        # PC8
              "EXIT"])
    c = seq(s, [{}, {}, {"store": "even"}, {}, {"store": "odd"}, {"store": "even"}, {}, {},
                {"store": "even"}])
    r = run("D3", s)
    ctx.check("MOV(RELU) SRF_M[2], GRF_A[1]: SRF_M[2] <- lane 0 (0xBC00), R has no effect",
              lanes_hex(splat(0xBC00)), lanes_hex(bus(r, c[2])), src)
    ctx.check("MOV(RELU) GRF_B[0], SRF_M[0]: GRF_B[0] <- 0x0000 in all lanes (same as bankside)",
              lanes_hex(splat(0x0000)), lanes_hex(bus(r, c[4], "odd")), src)
    ctx.check("MOV(RELU) EVEN_BANK, GRF_A[1]: the column gets GRF_A[1] unchanged",
              lanes_hex(g1), lanes_hex(bus(r, c[5])), src)
    ctx.check("MOV SRF_A[3], GRF_A[1] takes lane 0 ([TOP-ISA-29], same in both)",
              lanes_hex(splat(g1[0])), lanes_hex(bus(r, c[8])), "guide, Same in both")


NAN_CASES = [  # theory of operation, "NaN results compared": (op, a, b, "ANEMOS's model" column;
               # None = no result, the run doesn't finish)
    ("add", 0x7C00, 0xFC00, 0x7FFF), ("mul", 0x0000, 0x7C00, None),
    ("add", 0xFE00, 0x3C00, 0xFE00), ("mul", 0x7C01, 0x3C00, None),
    ("add", 0x7E01, 0xFE02, 0x7E01), ("add", 0xFE02, 0x7E01, 0xFE02),
    ("add", 0x3C00, 0xFE02, 0xFE02),
]


@probe("D4", "NaN bit patterns; a NaN into MUL, MAD, or an SRF_A operand of ADD", "[TOP-FP-6]")
def p_nan(ctx: Ctx):
    src = "theory of operation, NaN results compared (the \"ANEMOS's model\" column)"
    src_s = "theory of operation, NaN results compared (the survey: ANEMOS's model and NaNs)"
    NOT_DONE = f"no result: pim-cores doesn't finish (stopped after {HANG_S} s)"

    def one(name, op, a, b, srf=None):
        """op on GRF_A[0] (a) and GRF_A[1] (b), or SRF_A[0] / SRF_M[0] (srf);
        returns the stored lanes, or NOT_DONE."""
        s = Stream()
        s.grf("GRF_A", 0, a)
        s.grf("GRF_A", 1, b)
        if srf is not None:
            s.srf(srf[0], 0, srf[1])
        src1 = f"{srf[0]}[0]" if srf else "GRF_A[1]"
        s.kernel([f"{op} GRF_A[2], GRF_A[0], {src1}", "MOV EVEN_BANK, GRF_A[2]", "EXIT"])
        c = seq(s, [{}, {"store": "even"}])
        try:
            return bus(run(name, s, timeout=HANG_S), c[1])
        except Hang:
            return NOT_DONE

    adds = [x for x in NAN_CASES if x[0] == "add"]
    muls = [x for x in NAN_CASES if x[0] == "mul"]
    a = [x[1] for x in adds] + ramp(1.0)[:16 - len(adds)]
    b = [x[2] for x in adds] + ramp(0.5, 2.0)[:16 - len(adds)]
    got = one("D4_add", "ADD", a, b)
    for i, (op, x, y, an) in enumerate(adds):
        ctx.check(f"ADD 0x{x:04X}, 0x{y:04X}", f"0x{an:04X}", f"0x{got[i]:04X}", src)
    ctx.check("ADD, the lanes without a NaN: the exact sums",
              lanes_hex([fp16_op("add", x, y) for x, y in zip(a[5:], b[5:])]), lanes_hex(got[5:]), "[TOP-FP-3]")
    for k, (op, x, y, an) in enumerate(muls):
        got = one(f"D4_mul{k}", "MUL", splat(x), splat(y))
        ctx.check(f"MUL 0x{x:04X}, 0x{y:04X}", NOT_DONE if an is None else f"0x{an:04X}",
                  got if got == NOT_DONE else f"0x{got[0]:04X}", src)
    # Which NaN cases pim-cores finishes, beyond the table's: one run each.
    # Which NaN cases pim-cores finishes, one run each, against the survey
    # table (expected: the stored lanes, or NOT_DONE). The half value of a
    # quiet NaN 0x7E00 with 1.0 is 0x7E00 (the first NaN operand, quietened).
    one_, nan = splat(h(1.0)), splat(0x7E00)
    survey = []

    def surv(name, exp, got):
        seen = got if got == NOT_DONE else lanes_hex(got)
        if exp == "unstated":     # the spec says nothing: measured for #118, not checked
            survey.append(f"{name}: {seen}")
            return
        ctx.check(f"survey: {name}", NOT_DONE if exp is None else lanes_hex(exp), seen, src_s)

    for name, op, A, B, srf, exp in (
            ("ADD, NaN GRF operand: finishes, the half value", "ADD", nan, one_, None, nan),
            ("ADD, NaN SRF_A operand: doesn't finish", "ADD", one_, one_, ("SRF_A", 0x7E00), None),
            ("MUL, NaN GRF operand: doesn't finish", "MUL", nan, one_, None, None),
            ("MUL, NaN SRF_M operand: doesn't finish", "MUL", one_, one_, ("SRF_M", 0x7E00), None),
            ("MUL, Inf x 1 (no NaN): finishes, 0x7C00", "MUL", splat(0x7C00), one_, None, splat(0x7C00))):
        surv(name, exp, one(f"D4_s{len(survey)}", op, A, B, srf))
    for name, prog, pre, load, odd, exp in (
            ("MAD, NaN product (bank operand): doesn't finish", "MAD GRF_A[2], EVEN_BANK, SRF_M[0], SRF_A[0]",
             (h(1.0), h(1.0)), nan, False, None),
            ("MAD, NaN SRF_A addend: doesn't finish", "MAD GRF_A[2], EVEN_BANK, SRF_M[0], SRF_A[0]",
             (h(1.0), 0x7E00), one_, False, None),
            ("MAC, NaN product (bank operand): finishes, 0x7E00", "MAC GRF_B[2], EVEN_BANK, SRF_M[0]",
             (h(1.0), h(1.0)), nan, True, nan),
            ("ADD, NaN bank operand: finishes, the half value", "ADD GRF_A[2], EVEN_BANK, GRF_A[1]",
             (h(1.0), h(1.0)), nan, False, nan),
            # the guide's row "A NaN into MUL, MAD, or an SRF_A operand of ADD": no result
            ("MUL, NaN bank operand: doesn't finish (guide, differences table)", "MUL GRF_A[2], EVEN_BANK, SRF_M[0]",
             (h(1.0), h(1.0)), nan, False, None),
            ("MAC, NaN accumulator (GRF_B[2] = 0x7E00), bank operand 1.0", "MAC GRF_B[2], EVEN_BANK, SRF_M[0]",
             (h(1.0), h(1.0)), one_, True, "unstated")):
        s = Stream()
        s.srf("SRF_M", 0, pre[0])
        s.srf("SRF_A", 0, pre[1])
        s.grf("GRF_B", 2, nan if exp == "unstated" else one_)
        s.grf("GRF_A", 1, one_)
        s.kernel([prog, "MOV ODD_BANK, GRF_B[2]" if odd else "MOV EVEN_BANK, GRF_A[2]", "EXIT"])
        c = seq(s, [{"load": load}, {"store": "odd" if odd else "even"}])
        try:
            got = bus(run(f"D4_s{len(survey)}", s, timeout=HANG_S), c[1], "odd" if odd else "even")
        except Hang:
            got = NOT_DONE
        surv(name, exp, got)
    ctx.note("NaN cases the spec doesn't state, measured for #118 (one run each, the NaN in every lane):")
    for line in survey:
        ctx.note("    " + line)


# =====================================================================================
# Control
# =====================================================================================
@probe("D5", "Commands per JUMP fetch: 0 against 1", "[TOP-ISA-4]")
def p_jump_cmds(ctx: Ctx):
    src = "guide, JUMP: ANEMOS spends a command on every JUMP fetch; case A"
    r, cyc, steps = ctrl_run(ctx, "D5", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 2", "EXIT"], 9, src=src)
    seen = next(i + 1 for i, c in enumerate(cyc) if r.at(c)["PC"] == 2)
    ctx.check("commands for one run of the program, up to EXIT (3 MOVs, 3 JUMP fetches, EXIT)", 7, seen, src)


@probe("D6", "NOP n: ANEMOS counts n cycles and drops commands meanwhile", "[TOP-ISA-12]")
def p_nop(ctx: Ctx):
    src = "guide, NOP ([TOP-ISA-12], ANEMOS sentences, case F)"
    prog = ["NOP 3", "MOV EVEN_BANK, GRF_A[0]", "EXIT"]
    ctx.note("(a) NOP 3, one command per cycle:")
    r, cyc, _ = ctrl_run(ctx, "D6a", prog, 6, 1, src)
    ctx.check("(a) the store after NOP 3 decodes on command", 4,
              next(i + 1 for i, c in enumerate(cyc) if bus(r, c) is not None), src)
    ctx.note("(b) NOP 3, a command every 2nd cycle:")
    r, cyc, _ = ctrl_run(ctx, "D6b", prog, 6, 2, src)
    ctx.check("(b) the store after NOP 3 decodes on command (guide: the 3rd; bankside: the 4th)", 3,
              next(i + 1 for i, c in enumerate(cyc) if bus(r, c) is not None), src)
    ctx.note("(c) NOP 0, one command per cycle:")
    r, cyc, _ = ctrl_run(ctx, "D6c", ["NOP 0", "MOV EVEN_BANK, GRF_A[0]", "EXIT"], 260, 1, src)
    ctx.check("(c) NOP 0 lasts 256 commands: the store decodes on command", 257,
              next(i + 1 for i, c in enumerate(cyc) if bus(r, c) is not None), src)


@probe("D7", "JUMP with IMM1 = 0", "[TOP-ISA-13]")
def p_jump_imm1_0(ctx: Ctx):
    src = "guide, [TOP-ISA-13] (ANEMOS: taken, its 32-bit counter wraps to 2^32 - 1)"
    r, cyc, _ = ctrl_run(ctx, "D7", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 0", "EXIT"], 40, src=src)
    ctx.check("EXIT reached within 40 commands", False, any(r.at(c)["PC"] == 2 for c in cyc), src)
    ctx.note("2^32 - 1 jumps can't be run; the probe shows the JUMP taken 20 times in 40 commands, "
             "against bankside's never")


@probe("D8", "JUMP with IMM0 = 0 or above its PC", "[TOP-ISA-26]")
def p_jump_imm0(ctx: Ctx):
    src = "guide, Differences table and [TOP-ISA-14] options, case C"
    ctx.note("(a) IMM0 = 0 at PC 1:")
    r, cyc, _ = ctrl_run(ctx, "D8a", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -0, 3", "EXIT"], 8, src=src)
    ctx.check("(a) JUMP -0, 3 jumps to itself: IMM1 + 1 = 4 commands at PC 1", 4,
              sum(1 for c in cyc[:6] if r.at(c)["PC"] == 1), src)
    ctx.note("(b) IMM0 > PC: JUMP -5, 1 at PC 2:")
    r, cyc, _ = ctrl_run(ctx, "D8b", ["MOV EVEN_BANK, GRF_A[0]", "MOV EVEN_BANK, GRF_A[0]", "JUMP -5, 1",
                                       "EXIT"], 262, src=src, show=6)
    ctx.check("(b) the PC wraps to 253 (2 - 5 mod 256) and the word there reads 0 (NOP 0)",
              (253, 0), (r.at(cyc[3])["PC"], r.at(cyc[3])["instr"]), src)
    ctx.check("(b) ... then 256 commands later the program restarts at PC 0: the next store on command",
              260, next(i + 1 for i, c in enumerate(cyc) if i > 2 and bus(r, c) is not None), src)


@probe("D9", "JUMP at a JUMP's target or after a JUMP", "[TOP-ISA-27]")
def p_jump_jump(ctx: Ctx):
    src = "guide, Differences table (ANEMOS: no extra slot, every JUMP takes one)"
    ctrl_run(ctx, "D9", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 1", "JUMP -2, 1", "EXIT"], 16, src=src, show=16)


@probe("D10", "Nested loops: one loop state in both", "[TOP-ISA-28]")
def p_nested(ctx: Ctx):
    src = "guide, [TOP-ISA-28] (one jmp_act_reg/jmp_cnt_reg pair, case D)"
    ctrl_run(ctx, "D10", ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 1", "MOV EVEN_BANK, GRF_A[0]", "JUMP -3, 1",
                          "EXIT"], 24, src=src, show=24)


@probe("D11", "EXIT and the loop state", "[TOP-ISA-5]")
def p_exit_loop(ctx: Ctx):
    src = "guide, EXIT (ANEMOS: PC <- 0 only)"
    st_w = word("MOV EVEN_BANK, GRF_A[0]")
    k1 = ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 4", "EXIT"]
    k3 = ["MOV EVEN_BANK, GRF_A[0]", "JUMP -1, 1", "EXIT"]
    s = Stream()
    s.grf("GRF_A", 0, splat(h(1.0)))
    w1 = s.kernel(k1)
    s.idle(4)
    c1 = [s.pim(store=True), s.pim(store=True)]          # MOV, then the JUMP: loop started, cnt 3
    s.idle(6)
    s.crf(0, word("EXIT"))                                # a kernel that is just EXIT
    s.idle(4)
    c2 = [s.pim(store=True)]
    s.idle(6)
    w3 = s.kernel(k3)                                     # a fresh loop: body twice
    s.idle(4)
    c3 = [s.pim(store=True) for _ in range(9)]                # up to its EXIT
    r = run("D11", s)
    st = None
    exp_pc, exp_ex = [], []
    for crf, cyc in ((dict(enumerate(w1)), c1), ({**dict(enumerate(w1)), 0: word("EXIT")}, c2),
                     (dict(enumerate(w3)), c3)):
        steps, st = ctrl_model.predict(crf, cyc, st)
        exp_pc += [x.pc for x in steps]
        exp_ex.append(sum(1 for x in steps if x.executed and x.word == st_w))
    cyc = c1 + c2 + c3
    seen_pc = [r.at(c)["PC"] for c in cyc]
    ctx.check("PC at each command (run 1: MOV, JUMP -1, 4; run 2: EXIT; run 3: the fresh loop)",
              exp_pc, seen_pc, src)
    seen_body = sum(1 for c in c3 if bus(r, c) is not None)
    ctx.check("run 3's loop body (JUMP -1, 1: twice when started fresh) runs, before its EXIT, with the "
              "loop state left by run 1", exp_ex[2], seen_body, src)
    ctx.note(f"PC at the commands: run 1 {seen_pc[:2]}, run 2 {seen_pc[2:3]}, run 3 {seen_pc[3:]}; "
             f"run 3's body ran {seen_body} times (bankside: 2, since EXIT clears the loop state)")


@probe("D12", "Illegal words: no check in ANEMOS", "[TOP-ISA-2], [TOP-ISA-24]")
def p_illegal(ctx: Ctx):
    src = "guide, Illegal instructions (ANEMOS sentences and word table)"
    X, Y = splat(h(5.0)), splat(h(-7.0))
    # (a) reserved opcodes, each word with operand fields that would write GRF_A[0]
    resv = [f"OP={op} GRF_A[0], EVEN_BANK, SRF_A[1]" for op in (3, 6, 7, 12, 13, 14, 15)]
    s = Stream()
    s.grf("GRF_A", 0, X)
    s.grf("GRF_B", 0, X)
    s.grf("GRF_A", 1, splat(h(2.0)))
    words = s.kernel(resv + ["MOV EVEN_BANK, GRF_A[0]", "EXIT"])
    s.idle(4)
    ca = [s.pim(load=Y) for _ in resv]
    s.idle(6)
    cst = s.pim(store=True)
    s.idle(4)
    s.pim()                                                     # EXIT
    s.idle(6)
    # (b) MOV GRF_B[0], EVEN_BANK; (c) MAC GRF_A[0], GRF_A[1], EVEN_BANK;
    # (d) MOV GRF_A[2], <reserved code 6>; (e) ADD GRF_A[3], EVEN_BANK, ODD_BANK
    mov_resv = (4 << 28) | (0 << 25) | (6 << 22) | (2 << 10)
    s.grf("GRF_A", 2, X)
    s.grf("GRF_A", 3, X)
    k2 = ["MOV GRF_B[0], EVEN_BANK", "MOV ODD_BANK, GRF_B[0]",
          "MAC GRF_A[0], GRF_A[1], EVEN_BANK", "MOV EVEN_BANK, GRF_A[0]",
          f"0x{mov_resv:08X}", "MOV EVEN_BANK, GRF_A[2]",
          "ADD GRF_A[3], EVEN_BANK, ODD_BANK", "MOV EVEN_BANK, GRF_A[3]", "EXIT"]
    w2 = s.kernel(k2)
    s.idle(4)
    c2 = seq(s, [{"load": Y}, {"store": "odd"}, {"load": Y}, {"store": "even"}, {}, {"store": "even"},
                 {"load": Y}, {"store": "even"}])
    r = run("D12", s)
    # (a)
    steps, _ = ctrl_model.predict(dict(enumerate(words)), ca)
    ctx.check("(a) reserved opcodes 3, 6, 7, 12-15: the PC advances by one each",
              [x.pc for x in steps], [r.at(c)["PC"] for c in ca], src)
    wr = [w for fl in ("grfa", "grfb", "srf") for w in r.writes(fl, ca[0], ca[-1] + 4)]
    ctx.check("(a) ... and nothing is written (no GRF or SRF write enable)", [], wr, src)
    ctx.check("(a) ... GRF_A[0] keeps its value", lanes_hex(X), lanes_hex(bus(r, cst)), src)
    # (b)
    ctx.check("(b) MOV GRF_B[0], EVEN_BANK (0x43000000): no write, GRF_B[0] keeps its value",
              (lanes_hex(X), []), (lanes_hex(bus(r, c2[1], "odd")), r.writes("grfb", c2[0], c2[0] + 4)), src)
    # (c)
    comp = any(r.at(c)["fpu_mult_en"] == 1 for c in range(c2[2], c2[2] + 4))
    ctx.check("(c) MAC GRF_A[0], GRF_A[1], EVEN_BANK: computes (FPU enabled) but writes nothing",
              (True, [], lanes_hex(X)),
              (comp, r.writes("grfa", c2[2], c2[2] + 4) + r.writes("grfb", c2[2], c2[2] + 4),
               lanes_hex(bus(r, c2[3]))), src)
    # (d)
    wd = r.writes("grfa", c2[4], c2[4] + 4)
    ctx.check("(d) MOV GRF_A[2], <reserved SRC0 code 6>: GRF_A[2] written from the host bus (MUX_EXT)",
              [(c2[4], 2, 0)], wd, src)
    ctx.note(f"(d) words: (a) {', '.join(f'0x{w:08X}' for w in words[:7])}; (d) 0x{mov_resv:08X}; "
             f"GRF_A[2] after (d): {lanes_hex(bus(r, c2[5]))} (it held {lanes_hex(X)}): the host bus "
             f"carries 0 when the host writes nothing")
    # (e)
    we = r.writes("grfa", c2[6], c2[6] + 4)
    ctx.note(f"(e) ADD GRF_A[3], EVEN_BANK, ODD_BANK (0x{w2[6]:08X}, not traced in the spec): "
             f"writes {[(c - c2[6], i, MUX_NAME.get(m, m)) for c, i, m in we]} (cycle after the command, "
             f"index, source); GRF_A[3] after: {lanes_hex(bus(r, c2[7]))} (bank data on the even bus "
             f"only, {lanes_hex(Y)})")


@probe("D13", "MAD's addend other than SRF_A: legal in ANEMOS", "[TOP-ISA-23]")
def p_mad_src2(ctx: Ctx):
    src = ("guide, [TOP-ISA-23] (ANEMOS: GRF_A and GRF_B are used as the addend, indexed by SRC1#; a bank "
           "code adds +0)")
    bank = ramp(0.5, 0.5)
    addend = ramp(1.0, 1.0)
    s = Stream()
    s.srf("SRF_M", 2, h(2.0))
    s.grf("GRF_B", 2, addend)
    s.grf("GRF_A", 2, addend)
    k = ["MAD GRF_A[0], EVEN_BANK, SRF_M[2], GRF_B[2]", "MOV EVEN_BANK, GRF_A[0]",
         "MAD GRF_A[1], EVEN_BANK, SRF_M[2], GRF_A[2]", "MOV EVEN_BANK, GRF_A[1]",
         "MAD GRF_A[3], EVEN_BANK, SRF_M[2], EVEN_BANK", "MOV EVEN_BANK, GRF_A[3]", "EXIT"]
    s.kernel(k)
    c = seq(s, [{"load": bank}, {"store": "even"}, {"load": bank}, {"store": "even"},
                {"load": bank}, {"store": "even"}])
    r = run("D13", s)
    prod = [fp16_op("mul", x, h(2.0)) for x in bank]
    ctx.check("MAD GRF_A[0], EVEN_BANK, SRF_M[2], GRF_B[2] (0xA1110002): bank x 2 + GRF_B[2]",
              lanes_hex([fp16_op("add", p, a) for p, a in zip(prod, addend)]), lanes_hex(bus(r, c[1])), src)
    ctx.check("MAD GRF_A[1], EVEN_BANK, SRF_M[2], GRF_A[2]: bank x 2 + GRF_A[2]",
              lanes_hex([fp16_op("add", p, a) for p, a in zip(prod, addend)]), lanes_hex(bus(r, c[3])), src)
    ctx.check("MAD GRF_A[3], EVEN_BANK, SRF_M[2], EVEN_BANK: bank x 2 + 0, the rounded product alone",
              lanes_hex(prod), lanes_hex(bus(r, c[5])), src)


@probe("D14", "MAC's SRC2 as assembled: GRF_A (0) against GRF_B (1)", "[TOP-ISA-1], [TOP-ISA-10]")
def p_mac_src2(ctx: Ctx):
    src = "guide, MAC's SRC2 row (its decoder ignores it too)"
    acc, bank = ramp(1.0, 1.0), ramp(0.5, 0.5)
    w0, w1 = word("MAC GRF_B[0], EVEN_BANK, SRF_M[0]"), word("MAC GRF_B[1], EVEN_BANK, SRF_M[0], GRF_B")
    v0, v1 = word("MAC GRF_B[1], EVEN_BANK, SRF_M[0]"), w1     # same instruction, SRC2 0 and 1
    s = Stream()
    s.grf("GRF_B", 0, acc)
    s.grf("GRF_B", 1, acc)
    s.srf("SRF_M", 0, h(2.0))
    s.kernel([f"0x{w0:08X}", f"0x{w1:08X}", "MOV ODD_BANK, GRF_B[0]", "MOV ODD_BANK, GRF_B[1]", "EXIT"])
    c = seq(s, [{"load": bank}, {"load": bank}, {"store": "odd"}, {"store": "odd"}])
    r = run("D14", s)
    exp = lanes_hex([fp16_op("add", a, fp16_op("mul", b, h(2.0))) for a, b in zip(acc, bank)])
    ctx.check("`MAC GRF_B[1], EVEN_BANK, SRF_M[0]` with SRC2 = 0 and with SRC2 = 1 differ only in SRC2 "
              "(bits 18-16; here bit 16)", [16], [i for i in range(32) if (v0 ^ v1) >> i & 1], src)
    ctx.check("SRC2 = 0 and SRC2 = 1 give the same result, acc + bank x 2",
              (exp, exp), (lanes_hex(bus(r, c[2], "odd")), lanes_hex(bus(r, c[3], "odd"))), src)
    ctx.note(f"words: MAC GRF_B[0], EVEN_BANK, SRF_M[0] (SRC2 = GRF_A) 0x{w0:08X}; MAC GRF_B[1], "
             f"EVEN_BANK, SRF_M[0] with SRC2 = GRF_B 0x{w1:08X}")


@probe("D15", "MAD with a bank src0 and src1 = GRF_B: ANEMOS multiplies by the wrong GRF_B entry",
       "[TOP-ISA-19]")
def p_mad_bug(ctx: Ctx):
    src = ("guide, MAD (GRF_B[0], or the entry the next command's instruction reads through GRF_B's "
           "port 2; the table of probe D15)")
    mad = "MAD GRF_B[1], EVEN_BANK, GRF_B[3], SRF_A[3]"
    results = {}
    for case, before, after in (("a", None, None), ("b", None, "ADD GRF_A[7], GRF_A[0], GRF_B[5]"),
                                ("c", "ADD GRF_A[7], GRF_A[0], GRF_B[6]", None)):
        s = Stream()
        for k in range(8):
            s.grf("GRF_B", k, splat(h(k + 1.0)))
        s.grf("GRF_A", 0, splat(h(1.0)))
        s.srf("SRF_A", 3, h(0.0))
        prog = ([before] if before else []) + [mad] + ([after] if after else []) + \
               ["MOV ODD_BANK, GRF_B[1]", "EXIT"]
        s.kernel(prog)
        s.idle(4)
        cyc = [s.pim(load=splat(h(1.0))) if t == mad else s.pim() for t in prog[:-2]]
        s.idle(6)
        cst = s.pim(bank=1, store=True)
        r = run(f"D15{case}", s)
        got = bus(r, cst, "odd")
        results[case] = int(f(got[0])) - 1 if got and len(set(got)) == 1 else got
        ctx.note(f"({case}) " + "; ".join(prog[:-2]) + f" (one command per cycle): GRF_B[1] <- "
                 f"{lanes_hex(got)} = 1 x GRF_B[{results[case]}] + 0")
    ctx.check("(a) the MAD alone: it multiplies by GRF_B[0]", 0, results["a"], src)
    ctx.check("(b) the MAD, then an instruction reading GRF_B[5] through port 2: it multiplies by GRF_B[5]",
              5, results["b"], src)
    ctx.check("(c) an instruction reading GRF_B[6] through port 2, then the MAD: GRF_B[0], not the "
              "earlier index", 0, results["c"], src)
    ctx.note(f"entry read: (a) GRF_B[{results['a']}], (b) with the next instruction reading GRF_B[5] "
             f"through port 2: GRF_B[{results['b']}], (c) GRF_B[{results['c']}]")


@probe("D16", "FILL: not implemented in ANEMOS", "[TOP-ISA-16]")
def p_fill(ctx: Ctx):
    src = "guide, FILL (not implemented)"
    X, Y = splat(h(5.0)), splat(h(-7.0))
    s = Stream()
    s.grf("GRF_A", 0, X)
    words = s.kernel(["FILL GRF_A[0], EVEN_BANK", "FILL EVEN_BANK, GRF_A[0]", "MOV EVEN_BANK, GRF_A[0]", "EXIT"])
    c = seq(s, [{"load": Y}, {"store": "even"}, {"store": "even"}])
    r = run("D16", s)
    wr = [w for fl in ("grfa", "grfb", "srf") for w in r.writes(fl, c[0], c[1] + 4)]
    ctx.check("FILL GRF_A[0], EVEN_BANK and FILL EVEN_BANK, GRF_A[0]: no write, no store, PC + 1 each",
              ([], None, [0, 1]), (wr, bus(r, c[1]), [r.at(x)["PC"] for x in c[:2]]), src)
    ctx.check("GRF_A[0] keeps its value", lanes_hex(X), lanes_hex(bus(r, c[2])), src)
    ctx.note("words: " + ", ".join(f"0x{w:08X}" for w in words[:2]))


@probe("D17", "Configuration write while running: applied in ANEMOS", "[TOP-IF-8]")
def p_cfg_running(ctx: Ctx):
    src = "guide, Differences table and [TOP-IF-8] (ANEMOS applies a host write while a kernel runs)"
    src_never = ("[TOP-IF-8]: a host GRF write lands 3 cycles after its command, a PIM command inside its "
                 "4 bus cycles cancels it, so a host write and an instruction's write never meet")
    X, Y = h(3.0), h(-4.0)
    s = Stream()
    s.srf("SRF_M", 0, X)
    s.srf("SRF_M", 1, X)
    s.kernel(["MOV GRF_A[0], SRF_M[0]", "MOV EVEN_BANK, GRF_A[0]", "MOV GRF_A[0], SRF_M[0]",
              "MOV EVEN_BANK, GRF_A[0]", "NOP 8", "MOV GRF_A[1], SRF_M[1]", "MOV EVEN_BANK, GRF_A[1]", "EXIT"])
    c = seq(s, [{}, {"store": "even"}])
    s.srf("SRF_M", 0, Y)                                   # mid-kernel: PC = 2
    s.idle(GAP - 1)
    c += seq(s, [{}, {"store": "even"}])
    c_nop = s.pim()                                        # NOP 8 fetched
    s.idle(2)
    s.srf("SRF_M", 1, Y)                                   # inside the NOP's 8 cycles
    s.idle(10)
    c += seq(s, [{}, {"store": "even"}])
    s.pim()                                                # EXIT: PC back to 0
    # (c) a host GRF write (4 DQ cycles) with a PIM command in its 3rd cycle
    s.idle(4)
    s.crf(0, word("MOV EVEN_BANK, GRF_A[2]"))
    s.crf(1, word("EXIT"))
    s.idle(4)
    s.grf("GRF_A", 2, splat(h(1.0)))
    s.idle(4)
    k = s.cycle
    s.grf("GRF_A", 2, splat(h(9.0)))
    after_grf = s.cycle
    s.cycle = k + 2
    c_cut = s.pim(store=True)                              # PC 0: stores GRF_A[2]
    s.cycle = after_grf + 4
    c_chk = s.pim(store=True)                              # PC 1: EXIT
    s.idle(4)
    c_chk2 = s.pim(store=True)                             # PC 0 again
    s.idle(4)
    s.pim()                                                # PC 1: EXIT, back to PC 0
    # (d) the latest instruction write (a bank MAC, 3 cycles after its command)
    # against a host GRF write started on the next cycle
    s.idle(6)
    s.srf("SRF_M", 2, h(1.0))
    s.crf(0, word("MAC GRF_B[0], EVEN_BANK, SRF_M[2]"))
    s.idle(4)
    c_mac = s.pim(load=splat(h(1.0)))
    c_host = s.cycle
    s.grf("GRF_B", 1, splat(h(2.0)))
    r = run("D17", s)
    ctx.check("(a) SRF_M[0] written by the host between the kernel's commands: the kernel reads the new "
              "value", lanes_hex(splat(Y)), lanes_hex(bus(r, c[3])), src)
    ctx.check("(b) SRF_M[1] written by the host inside a NOP 8: applied", lanes_hex(splat(Y)),
              lanes_hex(bus(r, c[5])), src)
    grf_cut = [w for w in r.writes("grfa", k, k + 4)]
    ctx.check("(c) a host GRF write with a PIM command inside its 4 bus cycles: cancelled, GRF_A[2] keeps "
              "its value", lanes_hex(splat(h(1.0))), lanes_hex(bus(r, c_chk2)), src_never)
    ctx.note(f"(c) host write of GRF_A[2] (16 x 0x4880) from cycle {k}, its 4 DQ cycles cut by a PIM command "
             f"in cycle {c_cut} (pch_driver asserts that this doesn't happen; the assert is compiled out): "
             f"GRF_A writes in cycles {k}-{k + 4}: {grf_cut}; GRF_A[2] read back: {lanes_hex(bus(r, c_chk2))} "
             f"(it held 16 x 0x3C00): the host write is lost")
    mac_w = r.writes("grfb", c_mac, c_host + 6)
    ctx.note(f"(d) bank MAC into GRF_B[0] at cycle {c_mac}, host write of GRF_B[1] from cycle {c_host}: "
             f"GRF_B writes (cycle, index, source) {[(c, i, MUX_NAME.get(m, m)) for c, i, m in mac_w]}")
    lat = [c - c_host for c, _, m in mac_w if m == 0]
    mac_lat = [c - c_mac for c, _, m in mac_w if m != 0]
    ctx.check("(d) the host GRF write lands 3 cycles after its command; the latest instruction write, a bank "
              "MAC's, 3 after its own, one command earlier: separate cycles, two writes, none ORed",
              ([3], [3], 2), (lat, mac_lat, len({c for c, _, _ in mac_w})), src_never)


@probe("D18", "err_illegal and busy: no ANEMOS counterpart", "[TOP-ISA-2], [TOP-IF-7]", tool="probe_tb")
def p_ports(ctx: Ctx):
    src = "guide, Differences table (`err_illegal`: none; `busy` output: none)"
    s = Stream()
    s.kernel(["EXIT"])
    s.idle(2)
    s.pim()
    run("D18", s, binary="probe_tb")
    out = subprocess.run([str(BUILD / "probe_tb"), "D18", "ports"], cwd=RUNS / "D18", capture_output=True,
                         text=True, env={"SYSTEMC_DISABLE_COPYRIGHT_MESSAGE": "1"}).stdout
    ports = [ln.split()[1:] for ln in out.splitlines() if ln.startswith("PORT imc_pch.")]
    kinds = {}
    for _, k in ports:
        kinds[k] = kinds.get(k, 0) + 1
    outs = sorted(k for k in kinds if k not in ("sc_in",))
    ctx.check("imc_pch (one pseudo-channel) has no output but its two bank buses: no busy, no error flag",
              ["sc_inout_rv"], outs, src)
    ctx.note(f"imc_pch's ports by kind: {kinds} (the inputs: clk, rst, RD, WR, ACT, AB_mode, pim_mode, "
             f"bank_addr, row_addr, col_addr, DQ; the inouts: even_buses, odd_buses)")


@probe("D19", "Index values 8 to 31", "programmer's guide, ANEMOS's layout")
def p_index(ctx: Ctx):
    src = "guide, Differences table (files of 8 entries; read 0 above 7, ignore a write; read, not run)"
    X0, X1, Z2 = splat(h(10.0)), splat(h(11.0)), h(12.0)
    s = Stream()
    s.grf("GRF_A", 0, X0)
    s.grf("GRF_A", 1, X1)
    s.srf("SRF_M", 2, Z2)
    k = ["MOV GRF_A[9], EVEN_BANK", "MOV EVEN_BANK, GRF_A[1]", "MOV EVEN_BANK, GRF_A[12]",
         "MOV SRF_M[10], GRF_A[0]", "MOV GRF_A[2], SRF_M[10]", "MOV EVEN_BANK, GRF_A[2]",
         "MOV GRF_A[3], SRF_M[2]", "MOV EVEN_BANK, GRF_A[3]", "EXIT"]
    s.kernel(k)
    c = seq(s, [{"load": splat(h(-1.0))}, {"store": "even"}, {"store": "even"}, {}, {}, {"store": "even"},
                {}, {"store": "even"}])
    r = run("D19", s)
    ctx.check("MOV GRF_A[9], EVEN_BANK: no entry written (GRF_A[1] is not GRF_A[9 mod 8])",
              lanes_hex(X1), lanes_hex(bus(r, c[1])), src)
    ctx.check("MOV EVEN_BANK, GRF_A[12]: the column gets 0", lanes_hex(splat(0)), lanes_hex(bus(r, c[2])), src)
    ctx.check("MOV GRF_A[2], SRF_M[10]: reads 0", lanes_hex(splat(0)), lanes_hex(bus(r, c[5])), src)
    ctx.check("MOV SRF_M[10], GRF_A[0] wrote nothing: SRF_M[2] keeps its value",
              lanes_hex(splat(Z2)), lanes_hex(bus(r, c[7])), src)
    ctx.note("the decoder enabled the writes with indices " + str(sorted({i for _, i, _ in r.writes('grfa')}
                                                                           | {i for _, i, _ in r.writes('srf')})))


@probe("D20", "Register files on reset: ANEMOS clears them", "[TOP-ARCH-5], [TOP-ARCH-9]", tool="probe_tb")
def p_reset(ctx: Ctx):
    src = "theory of operation, [TOP-ARCH-5] option (b) (rf_twoport, rf_threeport clear on reset)"
    dump = ["MOV EVEN_BANK, GRF_A[0]", "MOV ODD_BANK, GRF_B[0]", "MOV GRF_A[1], SRF_M[0]", "MOV EVEN_BANK, GRF_A[1]",
            "MOV GRF_A[2], SRF_A[0]", "MOV EVEN_BANK, GRF_A[2]", "EXIT"]
    seen = {}
    for mode in ("no reset", "reset"):
        s = Stream()
        s.grf("GRF_A", 0, splat(h(1.0)))
        s.grf("GRF_B", 0, splat(h(2.0)))
        s.srf("SRF_M", 0, h(3.0))
        s.srf("SRF_A", 0, h(4.0))
        s.kernel(["NOP 1", "EXIT"])
        s.idle(2)
        c0 = s.pim()                       # PC 0 -> 1
        s.idle(4)
        k = s.cycle                        # reset here (probe_tb reset-at=k) or not
        s.idle(4)
        crf_after = s.cycle
        s.idle(1)
        if mode == "no reset":
            s.pim()                        # EXIT at PC 1: back to PC 0 (the reset does it in the other run)
            s.idle(4)
        s.kernel(dump)
        s.idle(4)
        c = seq(s, [{"store": "even"}, {"store": "odd"}, {}, {"store": "even"}, {}, {"store": "even"}])
        r = run(f"D20_{mode.replace(' ', '_')}", s, binary="probe_tb",
                args=[f"reset-at={k}"] if mode == "reset" else [])
        seen[mode] = ([lanes_hex(bus(r, c[0])), lanes_hex(bus(r, c[1], "odd")), lanes_hex(bus(r, c[3])),
                       lanes_hex(bus(r, c[5]))], r.at(crf_after)["PC"], r.at(crf_after)["instr"],
                      [r.at(x)["rst"] for x in (k - 1, k, k + 1)], r.at(c0 + 1)["PC"])
    z = lanes_hex(splat(0))
    ctx.check("after a reset: GRF_A[0], GRF_B[0], SRF_M[0], SRF_A[0] read 0", [z, z, z, z], seen["reset"][0], src)
    ctx.check("after a reset: PC = 0 and CRF[0] reads 0", (0, 0), seen["reset"][1:3], src)
    ctx.check("control run, no reset: the same entries keep the host's values",
              [lanes_hex(splat(h(1.0))), lanes_hex(splat(h(2.0))), lanes_hex(splat(h(3.0))),
               lanes_hex(splat(h(4.0)))], seen["no reset"][0], "the probe itself")
    ctx.note(f"rst around the injected reset (cycles k-1, k, k+1): {seen['reset'][3]}; PC before it: "
             f"{seen['reset'][4]}")


@probe("D21", "Write-through: ANEMOS's reads return the stored value", "[TOP-HAZ-1]")
def p_write_through(ctx: Ctx):
    src = "guide, Differences table (the stored, old value) and [TOP-HAZ-1]"
    old, new = splat(h(7.0)), splat(h(2.0))
    s = Stream()
    s.grf("GRF_A", 0, old)
    s.grf("GRF_A", 1, splat(h(1.0)))
    s.kernel(["ADD GRF_A[0], GRF_A[1], GRF_A[1]", "MOV EVEN_BANK, GRF_A[0]", "MOV EVEN_BANK, GRF_A[0]", "EXIT"])
    s.idle(4)
    c = [s.pim(), s.pim(store=True), s.pim(store=True)]
    r = run("D21", s)
    w = r.writes("grfa", c[0], c[2])
    ctx.check("the ADD's write of GRF_A[0] is enabled in the cycle of the next command", [(c[1], 0, 1)], w, src)
    ctx.check("a store of GRF_A[0] in that cycle reads the old value; one cycle later, the new one",
              (lanes_hex(old), lanes_hex(new)), (lanes_hex(bus(r, c[1])), lanes_hex(bus(r, c[2]))), src)


@probe("D22", "GRF_B read ports: ANEMOS ORs the MAC accumulator's index into port 1's", "[TOP-ARCH-10]")
def p_grfb_port(ctx: Ctx):
    src = ("guide, GRF_B read ports: the MAC and the instruction that reads GRF_B through port 1 1 command "
           "after a MAC with register sources, or 2 commands after a MAC with a bank operand, both read the "
           "entry at the ORed index")
    table = []
    for kind, mac in (("RF", "MAC GRF_B[1], GRF_A[0], SRF_M[0]"), ("bank", "MAC GRF_B[1], EVEN_BANK, SRF_M[0]")):
        for d in (1, 2, 3):
            s = Stream()
            for k in range(8):
                s.grf("GRF_B", k, splat(h(k + 1.0)))
            s.grf("GRF_A", 0, splat(h(1.0)))
            s.srf("SRF_M", 0, h(16.0))
            prog = [mac] + ["NOP 1"] * (d - 1) + ["MOV ODD_BANK, GRF_B[2]", "MOV ODD_BANK, GRF_B[1]", "EXIT"]
            s.kernel(prog)
            s.idle(4)
            cm = s.pim(load=splat(h(1.0)) if kind == "bank" else None)
            for _ in range(d - 1):
                s.pim()
            cr = s.pim(bank=1, store=True)
            s.idle(6)
            ca = s.pim(bank=1, store=True)
            r = run(f"D22_{kind}_{d}", s)
            rd = bus(r, cr, "odd")
            acc = bus(r, ca, "odd")
            rd_idx = int(f(rd[0])) - 1                  # GRF_B[k] holds k + 1
            acc_idx = int(f(acc[0]) - 16.0) - 1         # GRF_B[1] <- GRF_B[acc] + 1 x 16
            table.append((kind, d, rd_idx, acc_idx))
            exp = (3, 3) if d == {"RF": 1, "bank": 2}[kind] else (2, 1)
            ctx.check(f"{kind} MAC, reader {d} command(s) later: (index the reader reads, index the MAC "
                      f"accumulates from)", exp, (rd_idx, acc_idx), src)
    ctx.note("MAC GRF_B[1] (accumulator index 1), then MOV ODD_BANK, GRF_B[2] (port 1, index 2) d "
             "commands later, NOP 1 between; 1 | 2 = 3. (kind, d, reader's index, MAC's accumulator "
             f"index): {table}")


# Write latency L, cycles after the command: theory of operation, "ANEMOS's
# timing, compared" (MOV from a register 0; bank load 1; ADD, MUL 1, with a
# bank operand 2; MAD, MAC 2, with a bank operand 3).
D23_LAT = {"load": 1, "ADD": 1, "ADD bank": 2, "MUL": 1, "MUL bank": 2, "MAD": 2, "MAD bank": 3}


@probe("D23", "When writes land: at the instruction's own latency, 0 to 3 cycles after its command",
       "[TOP-PIPE-1]")
def p_pipe(ctx: Ctx):
    src = "theory of operation, ANEMOS's timing, compared (the table and its write rule)"
    # Values: every outcome is a different number. Case H: GRF_A[1] = 0.5,
    # SRF_M[1] = the MOV's value. SRF_M[3] and SRF_A[3] are there to show an
    # ORed SRF read (index 2 | 1 = 3, see D26).
    O, M, BANK = h(-3.0), h(7.0), h(0.75)
    prods = [("load", "MOV GRF_A[0], EVEN_BANK", True, BANK),
             ("ADD", "ADD GRF_A[0], GRF_A[1], GRF_A[1]", False, h(1.0)),
             ("ADD bank", "ADD GRF_A[0], EVEN_BANK, GRF_A[1]", True, h(1.25)),
             ("MUL", "MUL GRF_A[0], GRF_A[1], SRF_M[2]", False, h(2.0)),
             ("MUL bank", "MUL GRF_A[0], EVEN_BANK, SRF_M[2]", True, h(3.0)),
             ("MAD", "MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]", False, h(2.25)),
             ("MAD bank", "MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_A[2]", True, h(3.25))]
    res = {}
    for name, text, ld, P in prods:
        cells = []
        for d in (1, 2, 3, 4):
            s = Stream()
            s.grf("GRF_A", 0, splat(O))
            s.grf("GRF_A", 1, splat(h(0.5)))
            s.srf("SRF_M", 1, M)
            s.srf("SRF_M", 2, h(4.0))
            s.srf("SRF_A", 2, h(0.25))
            s.srf("SRF_M", 3, h(8.0))
            s.srf("SRF_A", 3, h(16.0))
            prog = [text] + ["NOP 1"] * (d - 1) + ["MOV GRF_A[0], SRF_M[1]", "MOV EVEN_BANK, GRF_A[0]", "EXIT"]
            s.kernel(prog)
            s.idle(4)
            cp = s.pim(load=splat(BANK) if ld else None)
            for _ in range(d - 1):
                s.pim()
            cm = s.pim()
            s.idle(6)
            cs = s.pim(store=True)
            r = run(f"D23_{name.replace(' ', '_')}_{d}", s)
            w = [(c - cp, i, MUX_NAME.get(m, m)) for c, i, m in r.writes("grfa", cp, cm + 4)]
            cells.append((d, bus(r, cs)[0], w, cm - cp))
        res[name] = (text, P, cells)

    lat = {n: [x[0] for x in c[3][2] if x[2] != "SRF"][0] for n, (_, _, c) in res.items()}
    mov_lat = [[x[0] for x in c[3][2] if x[2] == "SRF"][0] - c[3][3] for _, _, c in res.values()]

    def outcome(name, P, got, w, dm):
        if dm == lat[name] and len(w) == 1:   # first: a merged write can take the load's column, P
            return f"0x{got:04X}: both writes in one cycle, one write with the select ORed to '{w[0][2]}'"
        if got == M:
            return "in order (the MOV's value)"
        if got == P:
            return "out of order (the older write lands last)"
        return f"0x{got:04X}: neither value (an operand read ORed with the MOV's SRF read, D26)"

    for name, (text, P, cells) in res.items():
        ctx.note(f"{name}: `{text}` (result 0x{P:04X}) writes {lat[name]} cycle(s) after its command")
        for d, got, w, dm in cells:
            ctx.note(f"    MOV GRF_A[0], SRF_M[1] (0x{M:04X}) {d} command(s) later: GRF_A[0] = "
                     f"{outcome(name, P, got, w, dm)}; GRF_A writes (cycles after the producer's command, "
                     f"index, source): {w}")
    # What the spec says.
    ctx.check("a MOV from a register writes in its own command's cycle (L = 0)", [0] * len(res), mov_lat, src)
    ctx.check("each producer's write latency L, as the table: " + ", ".join(f"{n} {L}" for n, L in D23_LAT.items()),
              [D23_LAT[n] for n in res], [lat[n] for n in res], src)
    ctx.check("at d = L both writes fall in one cycle and become one write (one GRF_A write in the MOV's "
              "4 cycles)", {n: 1 for n in res},
              {n: len(c[D23_LAT[n] - 1][2]) for n, (_, _, c) in res.items()}, src)
    _, _, h_cells = res["ADD"]
    ctx.check("case H: ADD GRF_A[0], GRF_A[1], GRF_A[1], then MOV GRF_A[0], SRF_M[1] on the next command: "
              "one write from the undriven even bank bus, 0x0000", "0x0000", f"0x{h_cells[0][1]:04X}",
              "theory of operation, Worked cases: all writes in S5, case H")
    _, P, hp_cells = res["ADD bank"]
    ctx.check("case H': ADD GRF_A[0], EVEN_BANK, GRF_A[1] (L = 2), then the MOV on the next command: the "
              "ADD's write lands last, 1.25", f"0x{P:04X}", f"0x{hp_cells[0][1]:04X}",
              "theory of operation, Worked cases: all writes in S5, case H'")
    late = {n: [d for d, got, _, _ in c if got != M] for n, (_, _, c) in res.items()}
    ctx.check("the distances (commands) at which the MOV doesn't end in order: 1 to L for each producer "
              "(out of order below L, merged at L), so up to 3 with no margin",
              {n: list(range(1, D23_LAT[n] + 1)) for n in res}, late,
              "system testplan, VER-2 differences table, [TOP-PIPE-1] row (up to 3 commands, no margin)")


@probe("D24", "Bank read after a bank store to its column", "[TOP-HAZ-6]")
def p_bank_store(ctx: Ctx):
    src = "guide, Differences table (the store is driven on the bank bus in its own command's cycle)"
    X, Y = ramp(1.0, 1.0), ramp(-1.0, -1.0)
    s = Stream()
    s.grf("GRF_A", 0, X)
    s.grf("GRF_B", 0, Y)
    s.kernel(["MOV EVEN_BANK, GRF_A[0]", "MOV ODD_BANK, GRF_B[0]", "EXIT"])
    s.idle(4)
    ce = s.pim(store=True)
    s.idle(5)
    co = s.pim(bank=1, store=True)
    s.idle(5)
    r = run("D24", s)
    ctx.check("MOV EVEN_BANK, GRF_A[0]: GRF_A[0] on the even bus in its command's cycle, and in no other",
              [ce], [c for c in range(ce - 2, ce + 6) if bus(r, c) is not None], src)
    ctx.check("MOV ODD_BANK, GRF_B[0]: the same on the odd bus", [co],
              [c for c in range(co - 2, co + 6) if bus(r, c, "odd") is not None], src)
    ctx.check("the data stored", (lanes_hex(X), lanes_hex(Y)), (lanes_hex(bus(r, ce)), lanes_hex(bus(r, co, "odd"))),
              src)
    ctx.note("when a later read of the column sees the store is not in ANEMOS's unit: pim-cores has no "
             "bank; its driver supplies every read's data from the command file")


@probe("D25", "State before the first reset", "[TOP-IF-13]", tool="probe_tb")
def p_first_reset(ctx: Ctx):
    src = "interfaces.md, [TOP-IF-13] (ANEMOS's clocked threads run their reset branch at time 0)"
    s = Stream()
    s.kernel(["MOV EVEN_BANK, GRF_A[5]", "MOV GRF_A[6], SRF_A[5]", "MOV EVEN_BANK, GRF_A[6]", "EXIT"])
    c = seq(s, [{"store": "even"}, {}, {"store": "even"}])
    r = run("D25", s, binary="probe_tb", args=["no-reset"])
    ctx.check("rst never 0 in the run (probe_tb no-reset)", [], [i for i, x in enumerate(r.rows) if x["rst"] != 1],
              "the probe itself")
    ctx.check("without any reset: the first command decodes CRF[0] at PC 0, never-written entries read 0",
              (0, f"0x{word('MOV EVEN_BANK, GRF_A[5]'):08X}", lanes_hex(splat(0)), lanes_hex(splat(0))),
              (r.at(c[0])["PC"], f"0x{r.at(c[0])['instr']:08X}", lanes_hex(bus(r, c[0])), lanes_hex(bus(r, c[2]))),
              src)


@probe("D26", "Other shared read ports: a late operand read and the next command's read both get the ORed "
       "index", "[TOP-ARCH-10]")
def p_shared_ports(ctx: Ctx):
    src = ("guide, Other shared read ports; theory of operation, ANEMOS's timing, compared (a late read "
           "shares its port with a younger instruction's read; on the SRF port the select is ORed too, "
           "SRF_A wins)")
    cases = [
        ("SRF, MUL with a bank operand: SRF_M read one cycle after its command",
         ["MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "MOV GRF_A[5], SRF_M[1]"], True),
        ("SRF, MAD: SRF_A addend read one cycle after its command",
         ["MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]", "MOV GRF_A[5], SRF_M[1]"], False),
        ("GRF_A port 1, ADD with a bank operand: GRF_A source read one cycle after its command",
         ["ADD GRF_A[0], GRF_A[1], EVEN_BANK", "MOV GRF_A[5], GRF_A[2]"], True),
    ]
    for k, (what, prog, ld) in enumerate(cases):
        s = Stream()
        for i in range(4):
            s.grf("GRF_A", i, splat(h(i + 1.0)))           # GRF_A[i] = i + 1
        for i in range(4):
            s.srf("SRF_M", i, h(2.0 ** (i + 1)))            # SRF_M[i] = 2^(i+1)
            s.srf("SRF_A", i, h(-(2.0 ** (i + 1))))         # SRF_A[i] = -2^(i+1)
        s.kernel(prog + ["MOV EVEN_BANK, GRF_A[0]", "MOV EVEN_BANK, GRF_A[5]", "EXIT"])
        s.idle(4)
        s.pim(load=splat(h(1.0)) if ld else None)
        s.pim()
        s.idle(6)
        c0 = s.pim(store=True)
        s.idle(4)
        c5 = s.pim(store=True)
        r = run(f"D26_{k}", s)
        g0, g5 = f(bus(r, c0)[0]), f(bus(r, c5)[0])
        sm = lambda i: 2.0 ** (i + 1)                     # noqa: E731
        sa = lambda i: -(2.0 ** (i + 1))                  # noqa: E731
        # Both reads get the entry at index 2 | 1 = 3.
        if k == 0:     # the MUL's SRF_M[2] and the MOV's SRF_M[1]: both SRF_M[3]
            exp, how = (1.0 * sm(3), sm(3)), "(1 x SRF_M[3], SRF_M[3])"
        elif k == 1:   # the MAD's addend SRF_A[2] and the MOV's SRF_M[1]: both SRF_A[3] (select ORed)
            exp, how = (2.0 * sm(2) + sa(3), sa(3)), "(GRF_A[1] x SRF_M[2] + SRF_A[3], SRF_A[3])"
        else:          # the ADD's GRF_A[1] and the MOV's GRF_A[2], both port 1: both GRF_A[3]
            exp, how = (4.0 + 1.0, 4.0), "(GRF_A[3] + bank, GRF_A[3])"
        seen = (g0, g5)
        ctx.check(f"{what}; the next command reads index 1 (or 2): both read the entry at index 3 {how}",
                  exp, seen, src)
        ctx.note(f"({k}) {'; '.join(prog)}, one command per cycle: GRF_A[0] = {g0}, GRF_A[5] = {g5} "
                 f"(GRF_A[i] = i + 1, SRF_M[i] = 2^(i+1), SRF_A[i] = -2^(i+1); index 2 | 1 = 3)")


@probe("D27", "-0: ANEMOS's model writes every -0 lane to the bank as +0", "[TOP-FP-5], [TOP-FP-9]")
def p_neg_zero(ctx: Ctx):
    src = ("theory of operation, [TOP-FP-5] (ANEMOS and -0: +0 for every -0 lane, from the host, the bank "
           "or arithmetic)")
    pz = [0x0000, 0x3C00] * 8
    nz = [0x8000, 0x3C00] * 8
    s = Stream()
    s.grf("GRF_A", 1, nz)
    s.grf("GRF_A", 2, splat(h(5.0)))
    s.grf("GRF_A", 3, splat(h(-1.0)))
    s.grf("GRF_A", 4, splat(0x0000))
    s.kernel(["MOV EVEN_BANK, GRF_A[1]",                 # host-written -0
              "MOV GRF_A[0], EVEN_BANK", "MOV EVEN_BANK, GRF_A[0]",   # bank-loaded -0
              "MUL GRF_A[5], GRF_A[2], GRF_A[3]",        # 5 x -1 = -5 first (a non-zero result)
              "MUL GRF_A[5], GRF_A[4], GRF_A[3]",        # then 0 x -1 = -0
              "MOV EVEN_BANK, GRF_A[5]", "EXIT"])
    c = seq(s, [{"store": "even"}, {"load": nz}, {"store": "even"}, {}, {}, {"store": "even"}])
    r = run("D27", s)
    ctx.check("a host-written GRF entry with -0 lanes, stored to the bank: +0", lanes_hex(pz),
              lanes_hex(bus(r, c[0])), src)
    ctx.check("a bank column with -0 lanes, loaded and stored back: +0", lanes_hex(pz), lanes_hex(bus(r, c[2])), src)
    ctx.check("MUL 0 x -1 (-0 in IEEE 754), stored: +0", lanes_hex(splat(0x0000)), lanes_hex(bus(r, c[5])), src)


@probe("S1", "Same in both: the PC wraps from 31 to 0", "[TOP-ISA-8]")
def p_wrap(ctx: Ctx):
    src = "guide, [TOP-ISA-8] (its PC unit wraps from CRF_ENTRIES - 1 = 31 to 0)"
    prog = ["NOP 1"] * 31 + ["MOV EVEN_BANK, GRF_A[0]"]
    r, cyc, _ = ctrl_run(ctx, "S1", prog, 34, src=src, show=34)
    ctx.check("the store at PC 31 on command 32, then PC 0", (32, 0),
              (next(i + 1 for i, c in enumerate(cyc) if bus(r, c) is not None), r.at(cyc[32])["PC"]), src)


# --- main ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("probes", nargs="*", help="probe ids (default: all)")
    ap.add_argument("--break", dest="brk", metavar="ID", help="make every expected value of probe ID wrong")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for p in PROBES:
            print(f"{p.pid:4} {p.rule:32} {p.rows}")
        return 0
    want = [p for p in PROBES if not a.probes or p.pid in a.probes]
    if a.brk and a.brk not in {p.pid for p in PROBES}:
        raise SystemExit(f"--break: no probe {a.brk}")
    layout()
    if a.brk and a.brk not in {p.pid for p in want}:
        want.append(next(p for p in PROBES if p.pid == a.brk))
    RUNS.mkdir(parents=True, exist_ok=True)
    summary = []
    for p in want:
        ctx = Ctx(brk=(p.pid == a.brk))
        p.fn(ctx)
        bad = [c for c in ctx.checks if c.verdict == "DISAGREE"]
        unr = [c for c in ctx.checks if c.verdict == "UNREACHABLE"]
        verdict = "DISAGREE" if bad else "AGREE" if not unr else "AGREE*"
        print(f"\n=== {p.pid}  {p.rows}  ({p.rule}; {p.tool})"
              + ("   [broken on purpose: --break]" if ctx.brk else ""))
        for c in ctx.checks:
            print(f"  [{c.verdict}] {c.what}")
            if not c.agree:
                print(f"      spec says: {_show(c.spec, 24)}\n      ANEMOS:    {_show(c.seen, 24)}"
                      + (f"\n      (spec: {c.source})" if c.source else ""))
            else:
                print(f"      {_show(c.seen, 24)}")
        for n in ctx.notes:
            print(f"  - {n}")
        summary.append((p.pid, verdict, len(ctx.checks), len(bad), len(unr)))
    print("\n=== summary")
    for pid, v, n, nb, nu in summary:
        print(f"  {pid:4} {v:8} {n - nb - nu}/{n} checks agree" + (f", {nu} unreachable" if nu else ""))
    dis = [s for s in summary if s[1] == "DISAGREE"]
    print(f"\n{len(summary) - len(dis)} of {len(summary)} probes agree with the spec"
          + (f"; disagree: {', '.join(s[0] for s in dis)}" if dis else ""))
    return 1 if dis else 0


if __name__ == "__main__":
    sys.exit(main())
