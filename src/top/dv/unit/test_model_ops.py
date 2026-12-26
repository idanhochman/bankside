"""The model's instructions against NumPy, one instruction at a time. Owner: DV.

Plan: src/top/dv/unit_testplan.md, "test_model_ops.py and test_model_fp.py".
Each test loads the operands (configuration writes, bank columns), runs the
instruction and EXIT through the harness (`Model.step` and the v1 bank),
reads the destination (debug port, or the bank column at the slot's own
trigger address, [TOP-ARCH-8]) and compares it bit for bit with a value it
computes itself from the same operands: the lane routing written here from
the spec's table for the instruction, the arithmetic from np_oracle.py.
Every program is assembled with every rule check on, so it keeps the
programming rules; no report is expected.
"""
import numpy as np
import pytest

import asm
import isa
import np_oracle as npo
import spec_cases
from model_util import (Bench, nprng, pack, unpack, rand_fp16, rand_scalar, operand_text,
                        BANK_SEL)

ROWS = 1 << 14     # ROW_W = 14 (interfaces.md, Parameters)
COLS = 1 << 5      # COL_W = 5


def kind(name):
    return isa.OPERAND_KIND[name]


class Operands:
    """Loads each source with fresh random values and remembers them: a
    16-lane array for a GRF entry or the bank column, an int for an SRF
    entry. Indices are distinct within a file, so no two sources of one
    instruction alias unless the test asks."""

    def __init__(self, bench, g, rng):
        self.b, self.g, self.rng = bench, g, rng
        self.row, self.col = rng.randrange(ROWS), rng.randrange(COLS)
        self.used = {}

    def idx(self, name):
        free = [i for i in range(8) if i not in self.used.setdefault(name, set())]
        i = self.rng.choice(free)
        self.used[name].add(i)
        return i

    def load(self, name, idx=None, value=None):
        """Returns (operand text, value)."""
        if kind(name) == "bank":
            v = rand_fp16(self.g) if value is None else value
            self.b.bank(name, self.row, self.col, pack(v))
            return name, v
        idx = self.idx(name) if idx is None else idx
        if kind(name) == "srf":
            v = rand_scalar(self.g) if value is None else value
            self.b.load(name, idx, v)
        else:
            v = rand_fp16(self.g) if value is None else value
            self.b.load(name, idx, pack(v))
        return operand_text(name, idx), v


def vec(v):
    """A source as 16 lanes; an SRF value broadcast ([TOP-ISA-11])."""
    return np.full(16, v, dtype=np.uint16) if isinstance(v, int) else np.asarray(v, np.uint16)


def run_one(rng, build):
    """build(ops) loads the sources and returns (instruction text, dst
    name, dst index or None, expected value). Runs the instruction and
    EXIT, and returns (got, expected, bench)."""
    b = Bench()
    ops = Operands(b, nprng(rng), rng)
    text, dst, didx, want = build(ops)
    b.words = asm.assemble(text + "\nEXIT\n").words
    b.h.program(b.words)
    b.run([(ops.row, ops.col), (rng.randrange(ROWS), rng.randrange(COLS))])
    if kind(dst) == "bank":
        got = unpack(b.column(dst, ops.row, ops.col))
    elif kind(dst) == "srf":
        got = b.read(dst, didx)
    else:
        got = unpack(b.read(dst, didx))
    assert b.reports == [], [str(r) for r in b.reports]
    assert b.err_illegal() == 0
    return got, want, text


def check(got, want, text):
    if isinstance(want, (int, np.integer)):
        assert got == int(want), f"{text}: got 0x{got:04X}, want 0x{int(want):04X}"
        return
    want = np.asarray(want, dtype=np.uint16)
    bad = np.nonzero(got != want)[0]
    assert bad.size == 0, (f"{text}: lanes {bad.tolist()}: got "
                           f"{[hex(int(got[l])) for l in bad]}, want {[hex(int(want[l])) for l in bad]}")


# ------------------------------------------------------------------ MOV, FILL


def mov_expect(src_name, dst_name, v, relu):
    """[TOP-ISA-15]'s table: GRF or bank -> GRF or bank: the 16 lanes;
    SRF -> GRF: broadcast ([TOP-ISA-11]); GRF -> SRF: lane 0
    ([TOP-ISA-29]); SRF -> SRF: the value. ReLU after lane 0 is taken
    ([TOP-ISA-30])."""
    if kind(dst_name) == "srf":
        s = np.array([v if isinstance(v, int) else v[0]], dtype=np.uint16)
        return int((npo.relu(s) if relu else s)[0])
    x = vec(v)
    return npo.relu(x) if relu else x


def mov_build(pair, relu, mnem="MOV", src_value=None):
    def build(ops):
        s_text, v = ops.load(pair["src0"], value=src_value)
        d_idx = None if kind(pair["dst"]) == "bank" else ops.idx(pair["dst"])
        d_text = operand_text(pair["dst"], d_idx)
        m = mnem + ("(RELU)" if relu and mnem == "MOV" else "")
        return f"{m} {d_text}, {s_text}", pair["dst"], d_idx, mov_expect(pair["src0"], pair["dst"], v, relu)
    return build


MOV_PAIRS = isa.legal_combinations("MOV")
FILL_PAIRS = isa.legal_combinations("FILL")


def test_mov_pairs(rng):
    assert len(MOV_PAIRS) == 20
    for pair in MOV_PAIRS:
        for _ in range(3):
            check(*run_one(rng, mov_build(pair, relu=False)))


def test_mov_relu_pairs(rng):
    g = nprng(rng)
    for pair in MOV_PAIRS:
        for _ in range(3):
            check(*run_one(rng, mov_build(pair, relu=True)))
        if kind(pair["src0"]) == "grf" and kind(pair["dst"]) == "srf":
            # [TOP-ISA-30]: ReLU after lane 0 is selected. Lane 0 negative and
            # the others positive, then the reverse.
            for lane0_neg in (True, False):
                v = rand_fp16(g) & 0x7FFF
                if lane0_neg:
                    v[0] |= 0x8000
                else:
                    v[1:] |= 0x8000
                check(*run_one(rng, mov_build(pair, relu=True, src_value=v)))


def test_fill_pairs(rng):
    """[TOP-ISA-16]: FILL is MOV with R = 0 on the four bank pairs; R is
    ignored, so a FILL word with R = 1 (built with encode(): the assembler
    rejects FILL(RELU)) copies the bits too."""
    assert len(FILL_PAIRS) == 4
    for pair in FILL_PAIRS:
        for _ in range(3):
            check(*run_one(rng, mov_build(pair, relu=False, mnem="FILL")))
        for _ in range(3):
            def build(ops, pair=pair):
                s_text, v = ops.load(pair["src0"])
                d_idx = None if kind(pair["dst"]) == "bank" else ops.idx(pair["dst"])
                f = {"dst": pair["dst"], "src0": pair["src0"], "relu": 1}
                if d_idx is not None:
                    f["dst_idx"] = d_idx
                else:
                    f["src0_idx"] = int(s_text.split("[")[1].rstrip("]"))
                w = asm.encode("FILL", **f)
                return f".word 0x{w:08X}", pair["dst"], d_idx, vec(v)
            check(*run_one(rng, build))


# ------------------------------------------------------------------ ALU


def alu_build(name, combo, rng):
    """One instruction of `name` with the operand combination `combo`
    ({dst, src0, src1[, src2]}), random indices and values."""
    def build(ops):
        s0_text, a = ops.load(combo["src0"])
        s1_text, b = ops.load(combo["src1"])
        d_idx = rng.randrange(8)
        d_text = f"{combo['dst']}[{d_idx}]"
        if name == "ADD":
            return f"ADD {d_text}, {s0_text}, {s1_text}", combo["dst"], d_idx, npo.add(vec(a), vec(b))
        if name == "MUL":
            return f"MUL {d_text}, {s0_text}, {s1_text}", combo["dst"], d_idx, npo.mul(vec(a), vec(b))
        if name == "MAD":
            # [TOP-ISA-20]: the addend is SRF_A[SRC1#]: src1's own index for a
            # register src1, any index 0 to 7 for a bank src1.
            j = (ops.idx("SRF_A") if kind(combo["src1"]) == "bank"
                 else int(s1_text.split("[")[1].rstrip("]")))
            _, c = ops.load("SRF_A", idx=j)
            return (f"MAD {d_text}, {s0_text}, {s1_text}, SRF_A[{j}]", combo["dst"], d_idx,
                    npo.mad(vec(a), vec(b), vec(c)))
        raise ValueError(name)
    return build


def all_combinations(rng, name, count):
    """Every legal combination of `name`, three times each."""
    combos = isa.legal_combinations(name)
    assert len(combos) == count
    for combo in combos:
        for _ in range(3):
            check(*run_one(rng, alu_build(name, combo, rng)))


def test_add(rng):
    """[TOP-ISA-17], [TOP-FP-2]: every legal combination, against a + b."""
    all_combinations(rng, "ADD", 40)


def test_mul(rng):
    """[TOP-ISA-18], [TOP-FP-2]: every legal combination, against a * b."""
    all_combinations(rng, "MUL", 32)


def test_mad(rng):
    """[TOP-ISA-19], [TOP-ISA-22], [TOP-FP-3]: every legal combination,
    against (a * b) + c. [TOP-ISA-20]: with a bank src1, SRC1# 0 to 7
    picks the addend; the other SRF_A entries hold different values, so a
    wrong index shows."""
    all_combinations(rng, "MAD", 32)
    for src1, src0 in (("EVEN_BANK", "GRF_A"), ("ODD_BANK", "GRF_B")):
        for j in range(8):
            def build(ops, j=j, src0=src0, src1=src1):
                adds = {}
                for k in range(8):
                    _, adds[k] = ops.load("SRF_A", idx=k)
                s0_text, a = ops.load(src0)
                _, b = ops.load(src1)
                return (f"MAD GRF_A[0], {s0_text}, {src1}, SRF_A[{j}]", "GRF_A", 0,
                        npo.mad(vec(a), vec(b), vec(adds[j])))
            check(*run_one(rng, build))


def test_mac(rng):
    """[TOP-ISA-21], [TOP-ISA-22], [TOP-FP-3], [TOP-HAZ-4]: every legal
    pair once, then chains of back-to-back MACs into several GRF_B
    entries, against acc + (a * b) in program order."""
    combos = isa.legal_combinations("MAC")
    assert len(combos) == 16
    g = nprng(rng)
    for combo in combos:
        def build(ops, combo=combo):
            i = ops.idx("GRF_B")
            _, acc = ops.load("GRF_B", idx=i)
            s0_text, a = ops.load(combo["src0"])
            s1_text, b = ops.load(combo["src1"])
            return (f"MAC GRF_B[{i}], {s0_text}, {s1_text}", "GRF_B", i,
                    npo.mac_chain(acc, [(vec(a), vec(b))]))
        check(*run_one(rng, build))

    # Chains: two accumulators interleaved, 3 to 12 MACs each, register and
    # bank sources; one trigger per slot, each with its own column.
    for _ in range(6):
        b = Bench()
        accs = {}
        for i in (2, 5):
            accs[i] = rand_fp16(g)
            b.load("GRF_B", i, pack(accs[i]))
        srcs = {}
        for f in ("GRF_A",):
            for k in range(8):
                srcs[(f, k)] = rand_fp16(g)
                b.load(f, k, pack(srcs[(f, k)]))
        for k in range(8):
            srcs[("SRF_M", k)] = rand_scalar(g)
            b.load("SRF_M", k, srcs[("SRF_M", k)])
        lines, pairs, triggers = [], {2: [], 5: []}, []
        for n in range(rng.randrange(6, 25)):
            i = rng.choice((2, 5))
            col = n
            kind0 = rng.choice(("GRF_A", "EVEN_BANK"))
            if kind0 == "EVEN_BANK":
                col_v = rand_fp16(g)
                b.bank("EVEN_BANK", 1, col, pack(col_v))
                k1 = rng.randrange(8)
                kind1 = rng.choice(("GRF_A", "SRF_M"))
                lines.append(f"MAC GRF_B[{i}], EVEN_BANK, {kind1}[{k1}]")
                pairs[i].append((col_v, vec(srcs[(kind1, k1)])))
            else:
                k0, k1 = rng.randrange(8), rng.randrange(8)
                kind1 = rng.choice(("GRF_A", "SRF_M"))
                lines.append(f"MAC GRF_B[{i}], GRF_A[{k0}], {kind1}[{k1}]")
                pairs[i].append((srcs[("GRF_A", k0)], vec(srcs[(kind1, k1)])))
            triggers.append((1, col))
        text = "\n".join(lines) + "\nEXIT\n"
        b.h.program(asm.assemble(text).words)
        b.run(triggers + [(0, 0)])
        for i in (2, 5):
            check(unpack(b.read("GRF_B", i)), npo.mac_chain(accs[i], pairs[i]), text)
        assert b.reports == []


def test_srf_broadcast(rng):
    """[TOP-ISA-11]: every SRF source of ADD (SRF_A as src0 and src1), MUL
    (SRF_M), MAD (SRF_M and the SRF_A addend), MAC (SRF_M) and MOV into a
    GRF, with GRF operands whose 16 lanes all differ."""
    cases = [
        ("ADD", {"dst": "GRF_A", "src0": "SRF_A", "src1": "GRF_B"}),
        ("ADD", {"dst": "GRF_B", "src0": "GRF_A", "src1": "SRF_A"}),
        ("MUL", {"dst": "GRF_A", "src0": "GRF_B", "src1": "SRF_M"}),
        ("MAD", {"dst": "GRF_B", "src0": "GRF_A", "src1": "SRF_M"}),
        ("MAD", {"dst": "GRF_A", "src0": "GRF_B", "src1": "GRF_A"}),   # SRF_A addend
    ]
    for _ in range(4):
        for name, combo in cases:
            check(*run_one(rng, alu_build(name, combo, rng)))
        for dst in ("GRF_A", "GRF_B"):
            for src in ("SRF_M", "SRF_A"):
                check(*run_one(rng, mov_build({"src0": src, "dst": dst}, relu=False)))

        def build(ops):
            _, acc = ops.load("GRF_B", idx=3)
            s0_text, a = ops.load("GRF_A")
            s1_text, m = ops.load("SRF_M")
            return (f"MAC GRF_B[3], {s0_text}, {s1_text}", "GRF_B", 3,
                    npo.mac_chain(acc, [(vec(a), vec(m))]))
        check(*run_one(rng, build))


def test_lane_numbering(rng):
    """[TOP-ISA-29], [TOP-ARCH-2]: lane l is bits 16l + 15 to 16l. The
    operands hold l + 1 (as FP16) in lane l, packed here by bit position;
    each lane-wise instruction gives the lane-l result in lane l."""
    idx = npo.bits(np.arange(1, 17, dtype=np.float16))        # 1.0 ... 16.0
    two = np.full(16, 0x4000, dtype=np.uint16)                 # 2.0
    cases = [
        ("MOV GRF_B[1], GRF_A[1]", idx),
        ("ADD GRF_B[1], GRF_A[1], GRF_A[2]", npo.add(idx, two)),
        ("MUL GRF_B[1], GRF_A[1], GRF_A[2]", npo.mul(idx, two)),
        ("MAD GRF_B[1], GRF_A[1], GRF_A[2], SRF_A[2]", npo.mad(idx, two, two)),
        ("MAC GRF_B[1], GRF_A[1], GRF_A[2]", npo.mac_chain(two, [(idx, two)])),
        ("MOV EVEN_BANK, GRF_A[1]", idx),
    ]
    for text, want in cases:
        b = Bench(text + "\nEXIT\n")
        b.load("GRF_A", 1, pack(idx))
        b.load("GRF_A", 2, pack(two))
        b.load("GRF_B", 1, pack(two))
        b.load("SRF_A", 2, 0x4000)
        b.run([(4, 7), (0, 0)])
        got = (unpack(b.column("EVEN_BANK", 4, 7)) if "BANK" in text
               else unpack(b.read("GRF_B", 1)))
        check(got, want, text)
        # and the bits of lane l really are 16l + 15 to 16l
        raw = b.column("EVEN_BANK", 4, 7) if "BANK" in text else b.read("GRF_B", 1)
        assert all(((raw >> (16 * l)) & 0xFFFF) == want[l] for l in range(16))


def test_guide_kernels(rng):
    """The guide's GEMV partial sum and in-place ReLU loop (read from its
    text), on random data, against NumPy written here: sequential float16
    accumulation ([TOP-FP-3]) and sign-bit ReLU ([TOP-FP-8]); the loop's
    body runs n times ([TOP-ISA-3])."""
    g = nprng(rng)
    # GEMV: slot 0 loads the partial sums from ODD_BANK; slots 1 to 8 each
    # read one weight column (EVEN, ODD, EVEN, ...) times x_k = SRF_M[k];
    # 2 NOP slots; the store of the sums to ODD_BANK; EXIT.
    for _ in range(4):
        b = Bench(spec_cases.gemv())
        row = rng.randrange(ROWS)
        y = rand_fp16(g)
        b.bank("ODD_BANK", row, 0, pack(y))
        x = [rand_scalar(g) for _ in range(8)]
        for k in range(8):
            b.load("SRF_M", k, x[k])
        w = [rand_fp16(g) for _ in range(8)]
        for k in range(8):
            b.bank("EVEN_BANK" if k % 2 == 0 else "ODD_BANK", row, 1 + k, pack(w[k]))
        triggers = [(row, 0)] + [(row, 1 + k) for k in range(8)] + [(row, 30), (row, 30), (row, 0), (row, 31)]
        b.run(triggers)
        want = npo.mac_chain(y, [(w[k], vec(x[k])) for k in range(8)])
        check(unpack(b.column("ODD_BANK", row, 0)), want, "GEMV")
        assert b.reports == []

    # ReLU loop over n columns: per column, a read of column k, two slots
    # of any command, a write of column k; then EXIT.
    for n in (1, 2, 5, 33):
        b = Bench(spec_cases.relu_loop(n))
        row = rng.randrange(ROWS)
        cols = {}
        for c in range(min(n, 32)):
            cols[c] = rand_fp16(g)
            # patterns ReLU must treat by the sign bit: -0, negative NaNs
            cols[c][rng.randrange(16)] = rng.choice([0x8000, 0xFC01, 0xFE00, 0xFFFF])
            b.bank("EVEN_BANK", row, c, pack(cols[c]))
        triggers = []
        for k in range(n):
            triggers += [(row, k % 32), (row, 31), (row, 31), (row, k % 32)]
        b.run(triggers + [(0, 0)])
        # Column k % 32 holds the ReLU of what was there when its read came
        # (for n > 32 the second pass reads the first pass's result).
        expect = dict(cols)
        for k in range(n):
            expect[k % 32] = npo.relu(expect[k % 32])
        for c, want in expect.items():
            check(unpack(b.column("EVEN_BANK", row, c)), want, f"ReLU loop n={n}, column {c}")
        assert b.reports == []
