"""Shared code of the ANEMOS probes (#116): ANEMOS-layout instruction words,
the host command stream, one run of ANEMOS, and what the run shows.

The probes run ANEMOS's own pseudo-channel simulator `pim-cores` (built by
../fetch_build.sh) on a command file DV writes, the same route as
../nop_exit.py, and read back two things:

- the VCD (`pch_wave.vcd`), one row per clock cycle with the values just
  before the rising edge that ends it (what the clocked logic samples);
- the bank stores, read from the bus in the VCD at each command cycle.

Every number a probe word is built from comes from the programmer's guide
(src/top/doc/programmers_guide.md: "ANEMOS's layout", "Opcodes and operand
codes") and from interfaces.md ([TOP-IF-9]: ANEMOS's host file codes). They
are checked against ANEMOS's own headers, as printed by DV's layout probe
(../layout.cpp), before any probe runs: a mismatch is a finding against the
guide. Only the Python standard library is used.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANEMOS_DIR = HERE.parent
sys.path.insert(0, str(ANEMOS_DIR))
import nop_exit  # noqa: E402  (layout() and read_vcd(), #112)

BUILD = ANEMOS_DIR / "sim" / "build"
RUNS = ANEMOS_DIR / "sim" / "run" / "probes"

# --- the guide's numbers ----------------------------------------------------
# Opcodes and operand codes: programmer's guide, "Opcodes and operand codes".
OPCODE = {"NOP": 0, "JUMP": 1, "EXIT": 2, "MOV": 4, "FILL": 5,
          "ADD": 8, "MUL": 9, "MAD": 10, "MAC": 11}
OPERAND = {"GRF_A": 0, "GRF_B": 1, "SRF_M": 2, "SRF_A": 3,
           "EVEN_BANK": 4, "ODD_BANK": 5}
# ANEMOS's layout: programmer's guide, "ANEMOS's layout" (lsb of each field).
FIELD = {"OPCODE": 28, "DST": 25, "SRC0": 22, "SRC1": 19, "SRC2": 16,
         "R": 15, "A": 15, "DST#": 10, "SRC0#": 5, "SRC1#": 0,
         "IMM0": 11, "IMM1": 0}
INDEX_BITS = 5          # DST#, SRC0#, SRC1#: 5 bits in ANEMOS
# ANEMOS's host file codes, in the row bits of its memory map ([TOP-IF-9]).
HOST_FILE = {"CRF": 0, "SRF_M": 1, "SRF_A": 2, "GRF_A": 3, "GRF_B": 4}

# The same, as ANEMOS's headers name them (printed by ../layout.cpp).
_HEADER = {
    **{f"OP_{k}": v for k, v in OPCODE.items()},
    **{f"OPC_{k}": v for k, v in OPERAND.items()},
    "OPCODE_END": FIELD["OPCODE"], "DST_END": FIELD["DST"], "SRC0_END": FIELD["SRC0"],
    "SRC1_END": FIELD["SRC1"], "SRC2_END": FIELD["SRC2"], "RELU_BIT": FIELD["R"],
    "AAM_BIT": FIELD["A"], "DST_N_END": FIELD["DST#"], "SRC0_N_END": FIELD["SRC0#"],
    "SRC1_N_END": FIELD["SRC1#"], "IMM0_END": FIELD["IMM0"], "IMM1_END": FIELD["IMM1"],
    "DST_N_STA": FIELD["DST#"] + INDEX_BITS - 1, "SRC0_N_STA": FIELD["SRC0#"] + INDEX_BITS - 1,
    "SRC1_N_STA": FIELD["SRC1#"] + INDEX_BITS - 1,
    "RF_CRF": HOST_FILE["CRF"], "RF_SRF_M": HOST_FILE["SRF_M"], "RF_SRF_A": HOST_FILE["SRF_A"],
    "RF_GRF_A": HOST_FILE["GRF_A"], "RF_GRF_B": HOST_FILE["GRF_B"],
    # sizes: theory of operation, "Register files" (CRF 32, GRF and SRF 8);
    # 16 lanes of 16 bits ([TOP-ISA-29])
    "CRF_ENTRIES": 32, "GRF_ENTRIES": 8, "SRF_A_ENTRIES": 8, "SRF_M_ENTRIES": 8,
    "SIMD_WIDTH": 16, "WORD_BITS": 16,
}

LANES = 16
_L: dict | None = None


def layout() -> dict:
    """ANEMOS's constants (cached), after checking the guide's against them."""
    global _L
    if _L is None:
        if not (BUILD / "pim-cores").exists():
            raise SystemExit(f"no ANEMOS build in {BUILD}: run src/top/dv/anemos/fetch_build.sh first")
        L = nop_exit.layout(BUILD)
        errs = [f"{k}: spec {v}, ANEMOS {L.get(k)}" for k, v in _HEADER.items() if L.get(k) != v]
        if errs:
            raise SystemExit("FAIL: the spec's numbers don't match ANEMOS's headers:\n  " + "\n  ".join(errs))
        _L = L
    return _L


# --- instruction words, in ANEMOS's layout -----------------------------------
def _operand(tok: str) -> tuple[int, int | None]:
    tok = tok.strip()
    if "[" in tok:
        name, idx = tok.rstrip("]").split("[")
        return OPERAND[name.strip()], int(idx)
    return OPERAND[tok], None


def word(text: str) -> int:
    """One instruction in the guide's assembler syntax, encoded in ANEMOS's
    layout. Indices may be 0 to 31 (ANEMOS's fields are 5 bits wide). Extras
    for the probes: a raw word as `0x...`; `OP=n` for a raw opcode with the
    other fields of the rest of the line; `MAD d, s0, s1, X[j]` takes j as
    SRC1# when s1 is a bank (as ANEMOS's assembler and [TOP-ISA-20] do); `MAC`
    takes an optional 4th operand, the SRC2 code (ANEMOS's assembler writes
    GRF_A, 0); `SRC2=n` sets a raw SRC2 code."""
    text = text.split(";")[0].strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    head, _, rest = text.partition(" ")
    ops = [o.strip() for o in rest.split(",")] if rest.strip() else []
    relu = head.endswith("(RELU)")
    name = head.replace("(RELU)", "")
    extra = {}
    for o in list(ops):
        if "=" in o:
            k, v = o.split("=")
            extra[k.strip()] = int(v, 0)
            ops.remove(o)
    if name.startswith("OP="):
        op = int(name[3:], 0)
    else:
        op = OPCODE[name]
    w = op << FIELD["OPCODE"]
    if name in ("NOP", "JUMP", "EXIT"):
        if name == "NOP":
            w |= int(ops[0]) << FIELD["IMM0"]
        elif name == "JUMP":
            w |= (-int(ops[0])) << FIELD["IMM0"] | int(ops[1]) << FIELD["IMM1"]
        return w
    codes = [_operand(o) for o in ops]
    for (code, idx), f, fn in zip(codes[:3], ("DST", "SRC0", "SRC1"), ("DST#", "SRC0#", "SRC1#")):
        w |= code << FIELD[f]
        if idx is not None:
            assert 0 <= idx < 32, text
            w |= idx << FIELD[fn]
    if len(codes) == 4:
        code, idx = codes[3]
        w |= code << FIELD["SRC2"]
        if name == "MAD" and idx is not None:
            if codes[2][1] is None:              # bank src1: SRC1# holds j
                w |= idx << FIELD["SRC1#"]
            else:
                assert codes[2][1] == idx, f"{text}: SRC1# is the addend's index too"
    if "SRC2" in extra:
        w = (w & ~(7 << FIELD["SRC2"])) | extra["SRC2"] << FIELD["SRC2"]
    if relu:
        w |= 1 << FIELD["R"]
    return w


# --- FP16 lanes -----------------------------------------------------------------
def h(x: float) -> int:
    """float -> FP16 bits (IEEE binary16, round to nearest even: Python's
    struct 'e' codec). The probes use exactly representable values only."""
    return struct.unpack("<H", struct.pack("<e", x))[0]


def f(bits: int) -> float:
    return struct.unpack("<e", struct.pack("<H", bits))[0]


def fp16_op(op: str, a: int, b: int) -> int:
    """One FP16 operation, rounded once ([TOP-FP-3]); for non-NaN results only."""
    x, y = f(a), f(b)
    return h(x + y if op == "add" else x * y)


def splat(v: int) -> list[int]:
    return [v] * LANES


def lanes_hex(ls) -> str:
    if ls is None:
        return "(not driven)"
    if len(set(ls)) == 1:
        return f"16 x 0x{ls[0]:04X}"
    return "[" + " ".join(f"{v:04X}" for v in ls) + "]"


def to_words(ls: list[int]) -> list[int]:
    """16 lanes -> the 4 DQ words of 64 bits; lane l is bits 16l+15..16l."""
    assert len(ls) == LANES
    v = sum((x & 0xFFFF) << (16 * i) for i, x in enumerate(ls))
    return [(v >> (64 * j)) & (2**64 - 1) for j in range(4)]


def from_bus(v: int | None) -> list[int] | None:
    return None if v is None else [(v >> (16 * i)) & 0xFFFF for i in range(LANES)]


# --- the command stream --------------------------------------------------------
@dataclass
class Cmd:
    cycle: int
    kind: str            # "cfg" (host register-file write) or "pim" (a triggering command)
    text: str            # for the log


@dataclass
class Stream:
    """ANEMOS's command file (.sci0): one command per line, at a cycle.

    A host write to the CRF or an SRF takes one cycle; to a GRF, DQ_CLK = 4
    cycles (pch_driver serialises 256 bits on a 64-bit DQ), and the next
    command may come only after them. A PIM command (row MSB 0) triggers one
    decode: RD, with the bank column's 16 lanes if the instruction loads,
    or WR if it stores (the driver then records the bus)."""
    cycle: int = 1
    lines: list[str] = field(default_factory=list)
    cmds: list[Cmd] = field(default_factory=list)

    def _addr_rf(self, file: str, idx: int) -> int:
        L = layout()
        return (1 << L["RO_STA"]) | (HOST_FILE[file] << L["RO_END"]) | (idx << L["CO_END"])

    def _emit(self, addr: int, cmd: str, data: list[int], kind: str, text: str, width: int = 1):
        self.lines.append(f"{self.cycle} 0x{addr:x} {cmd}" + "".join(f" 0x{d:x}" for d in data))
        self.cmds.append(Cmd(self.cycle, kind, text))
        self.cycle += width

    def crf(self, idx: int, w: int):
        self._emit(self._addr_rf("CRF", idx), "WR", [w], "cfg", f"CRF[{idx}] <- 0x{w:08X}")

    def kernel(self, prog: list[str], at: int = 0) -> list[int]:
        words = [word(t) for t in prog]
        for i, w in enumerate(words):
            self.crf(at + i, w)
        return words

    def srf(self, file: str, idx: int, v: int):
        self._emit(self._addr_rf(file, idx), "WR", [v & 0xFFFF], "cfg", f"{file}[{idx}] <- 0x{v:04X}")

    def grf(self, file: str, idx: int, ls: list[int]):
        self._emit(self._addr_rf(file, idx), "WR", to_words(ls), "cfg",
                   f"{file}[{idx}] <- {lanes_hex(ls)}", width=layout()["DQ_CLK"])

    def pim(self, bank: int = 0, row: int = 0, col: int = 0, load: list[int] | None = None,
            store: bool = False, note: str = "") -> int:
        """One triggering command; returns its cycle. bank: 0-3 (odd = 1, 3:
        the bank LSB selects the bus that load data goes on and that a store
        is recorded from)."""
        L = layout()
        addr = (row << L["RO_END"]) | (bank << L["BA_END"]) | (col << L["CO_END"])
        assert row < (1 << (L["RO_STA"] - L["RO_END"])), "row MSB must be 0 for a PIM command"
        c = self.cycle
        self._emit(addr, "WR" if store else "RD", to_words(load) if load else [], "pim",
                   note or ("WR" if store else "RD"))
        return c

    def idle(self, n: int):
        self.cycle += n

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# --- running ANEMOS --------------------------------------------------------------
SIGNALS = ["rst", "RD", "WR", "PC", "instr", "crf_wr_en", "crf_wr_addr",
           "even_bus", "odd_bus",
           "grfa_wr_en", "grfa_wr_addr", "grfa_wr_from", "grfa_rd_addr1", "grfa_rd_addr2",
           "grfb_wr_en", "grfb_wr_addr", "grfb_wr_from", "grfb_rd_addr1", "grfb_rd_addr2",
           "srf_wr_en", "srf_wr_addr", "srf_wr_a_nm", "srf_rd_addr", "srf_rd_a_nm",
           "fpu_mult_en", "fpu_add_en"]


@dataclass
class Run:
    name: str
    stream: Stream
    rows: list[dict]           # rows[c] = values during driver cycle c
    folder: Path

    def at(self, c: int) -> dict:
        return self.rows[c]

    def store_at(self, c: int, bank: str = "even") -> list[int] | None:
        """The 16 lanes on a bank bus in cycle c, None if not driven (all z)."""
        return from_bus(self.rows[c][f"{bank}_bus"])

    def pim_cycles(self) -> list[int]:
        return [c.cycle for c in self.stream.cmds if c.kind == "pim"]

    def decoded(self) -> list[tuple[int, int]]:
        """(PC, word) the decoder sees at each PIM command."""
        return [(self.rows[c]["PC"], self.rows[c]["instr"]) for c in self.pim_cycles()]

    def writes(self, file: str, lo: int = 0, hi: int | None = None) -> list[tuple[int, int, int]]:
        """(cycle, index, wr_from) of every write the decoder enables on a GRF
        ('grfa', 'grfb') or the SRF ('srf') in cycles lo..hi."""
        hi = len(self.rows) - 1 if hi is None else hi
        out = []
        for c in range(lo, hi + 1):
            r = self.rows[c]
            if r[f"{file}_wr_en"] == 1:
                out.append((c, r[f"{file}_wr_addr"], r.get(f"{file}_wr_from")))
        return out


class Hang(Exception):
    """ANEMOS didn't finish the run within the time limit."""


def run(name: str, s: Stream, extra_idle: int = 8, binary: str = "pim-cores", args: list[str] = (),
        timeout: float = 60) -> Run:
    """Writes the command file, runs ANEMOS on it in sim/run/probes/<name>/,
    and reads the VCD. `extra_idle` cycles of nothing are added at the end so
    that pipelined writes complete (pch_driver itself waits 5)."""
    if extra_idle:
        # A trailing command that does nothing: RD with row MSB 1 (host
        # register-file mode) writes nothing (the interface unit enables a
        # host write only for WR) and decodes nothing; pch_driver prints a
        # warning for it. It keeps the simulation running until every
        # pipelined write is done.
        s.idle(extra_idle)
        s.lines.append(f"{s.cycle} 0x{1 << layout()['RO_STA']:x} RD")
    folder = RUNS / name
    (folder / "inputs" / "SystemC").mkdir(parents=True, exist_ok=True)
    (folder / "inputs" / "results").mkdir(parents=True, exist_ok=True)
    for stale in (folder / "pch_wave.vcd", folder / "pch_wave.fst"):
        stale.unlink(missing_ok=True)
    (folder / "inputs" / "SystemC" / f"{name}.sci0").write_text(s.text())
    try:
        sim = subprocess.run([str(BUILD / binary), name, *args], cwd=folder, capture_output=True, text=True,
                             env={**os.environ, "SYSTEMC_DISABLE_COPYRIGHT_MESSAGE": "1"}, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Hang(f"{binary} {name} didn't finish in {timeout:.0f} s ({s.cycle} cycles of commands)")
    if sim.returncode != 0:
        raise RuntimeError(f"{binary} exited {sim.returncode} on {name}:\n{sim.stdout}{sim.stderr}")
    rows = nop_exit.read_vcd(folder / "pch_wave.vcd", SIGNALS)
    # The review page's images are drawn from an FST (the waves tool reads FST
    # only); GTKWave's vcd2fst converts the VCD when it is installed.
    if shutil.which("vcd2fst"):
        subprocess.run(["vcd2fst", "pch_wave.vcd", "pch_wave.fst"], cwd=folder, check=True, capture_output=True)
    return Run(name, s, rows, folder)
