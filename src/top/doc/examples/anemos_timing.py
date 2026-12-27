"""ANEMOS's operand-read and write timing, as the theory of operation states
it, against every cell the #116 probes measured (#117).

The theory of operation ("ANEMOS's timing, compared") describes when ANEMOS's
model (cnm_framework, commit f2d4018, default defs.h, one command per cycle)
reads each operand and writes each result, counted in cycles from the
instruction's own command, and two consequences:

  - a read port read by two instructions in one cycle gives both the entry at
    the bit-wise OR of their indices (for the SRF, whose one port serves SRF_M
    and SRF_A, the SRF_A/SRF_M select is ORed too, SRF_A winning);
  - two writes to one register file in one cycle become one write whose
    index and source select are the bit-wise OR of the two.

This script is that description turned into a small cycle model, run on the
programs of probes D15, D22, D23 and D26 and of #118's
`test_runner_read_write_cycles` (section 7), and compared with what was
measured on ANEMOS itself (src/top/dv/doc/anemos_probes.md; the values below
are transcribed from `python3 -I src/top/dv/anemos/probes/run_probes.py D15
D22 D23 D26`, rerun at bankside commit 755799a). It does not run ANEMOS: it
shows that the stated rule predicts every measured cell, so the spec's
description is complete for those cases. It then traces cases H, H' and I of
the theory of operation under bankside's [TOP-PIPE-1] and under ANEMOS's
timing.

Port model (an assumption consistent with every measured case, not read from
ANEMOS's code): SRC0 of a GRF reads through port 1, SRC1 through port 2, the
MAC accumulator through GRF_B's port 1, and every SRF read through the one SRF
port. For a MAD with a bank SRC0 and SRC1 = GRF_B, ANEMOS's decoder puts SRC1#
on GRF_A's port 2 instead of GRF_B's ([TOP-ISA-19], #135), so the MAD adds
nothing to GRF_B port 2's index.

Run from the repo root:
    .venv/bin/python src/top/doc/examples/anemos_timing.py
Exits non-zero if any check fails. Standard library only.
"""
import struct
import sys

failures = []


def bits(x):
    return struct.unpack("<H", struct.pack("<e", x))[0]


def is_bank(s):
    return "BANK" in s


def parse(text):
    """'MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_A[2]' -> (op, dst, [srcs])."""
    op, rest = text.split(" ", 1)
    ops = [t.strip() for t in rest.split(",")]
    return op, ops[0], ops[1:]


def entry(s):
    f, i = s.rstrip("]").split("[")
    return f, int(i)


# --- the timing table of the theory of operation ----------------------------
# cycles after the instruction's own command
def timing(ins):
    """Returns (reads, write latency). A read is (cycle, port, operand, role):
    port is ('GRF_A', 1), ('GRF_B', 2), ('SRF',) ...; operand is the register
    the instruction names, or None for the MAD bug's missing GRF_B index."""
    op, dst, srcs = ins
    if op == "MOV":
        if is_bank(srcs[0]):
            return [], 1                                   # bank load
        f, _ = entry(srcs[0])
        port = ("SRF",) if f.startswith("SRF") else (f, 1)
        return [(0, port, srcs[0], "src")], 0              # register move, bank store
    bank = any(is_bank(s) for s in srcs)
    base = 1 if bank else 0
    reads = []
    for k, s in enumerate(srcs[:2]):
        if is_bank(s):
            continue
        f, _ = entry(s)
        if f.startswith("SRF"):
            reads.append((base, ("SRF",), s, f"src{k}"))
        elif op == "MAD" and bank and k == 1 and f == "GRF_B":
            # [TOP-ISA-19] bug: SRC1# goes to GRF_A's port 2; GRF_B port 2
            # carries only what another instruction puts there.
            reads.append((base, ("GRF_A", 2), s, "bug"))
            reads.append((base, ("GRF_B", 2), None, f"src{k}"))
        else:
            reads.append((base, (f, k + 1), s, f"src{k}"))
    if op == "MAD":
        reads.append((base + 1, ("SRF",), srcs[2], "addend"))
    if op == "MAC":
        reads.append((base + 1, ("GRF_B", 1), dst, "acc"))
    write = base + (2 if op in ("MAD", "MAC") else 1)
    return reads, write


SELECT = {"FPU": 1, "SRF": 4, "EVEN_BANK": 5}      # ANEMOS's GRF write-source codes (probe D23)


def anemos(prog, regs, bank=None):
    """prog: list of (command cycle, instruction text). regs: {'GRF_A[1]': 0.5, ...}.
    bank: the column a load or a bank operand reads, the same for every
    command. Returns (final registers, {instr#: {role: (index read, value)}},
    {instr#: stored lanes value}, [(cycle, file, [instr#...], index)] merged writes)."""
    regs = dict(regs)
    ins = [(c, parse(t)) for c, t in prog]
    plan = [(c, i, timing(x)) for i, (c, x) in enumerate(ins)]
    got = {i: {} for i in range(len(ins))}
    result, stores, merged = {}, {}, []
    last = max(c + w + 2 for c, _, (_, w) in plan)
    for t in range(0, last + 1):
        # reads of cycle t, grouped by port
        ports = {}
        for c, i, (reads, _) in plan:
            for dc, port, opnd, role in reads:
                if c + dc == t:
                    ports.setdefault(port, []).append((i, opnd, role))
        for port, users in ports.items():
            idx = 0
            files = set()
            for _, opnd, _ in users:
                if opnd is not None:
                    f, k = entry(opnd)
                    idx |= k
                    files.add(f)
            if port == ("SRF",):
                f = "SRF_A" if "SRF_A" in files else "SRF_M"
            else:
                f = port[0]
            for i, opnd, role in users:
                if role != "bug":
                    got[i][role] = (f"{f}[{idx}]", regs.get(f"{f}[{idx}]", 0.0))
        # results become known once their last read is done
        for c, i, (reads, w) in plan:
            op, dst, srcs = ins[i][1]
            if i in result or c + max([dc for dc, *_ in reads] + [0]) != t:
                continue
            g = got[i]
            if op != "MOV":
                vals = [bank if is_bank(s) else g[f"src{k}"][1] for k, s in enumerate(srcs[:2])]
            if op == "MOV":
                result[i] = bank if is_bank(srcs[0]) else g["src"][1]
            elif op == "ADD":
                result[i] = vals[0] + vals[1]
            elif op == "MUL":
                result[i] = vals[0] * vals[1]
            elif op == "MAD":
                result[i] = vals[0] * vals[1] + g["addend"][1]
            elif op == "MAC":
                result[i] = g["acc"][1] + vals[0] * vals[1]
        # writes at the end of cycle t, grouped by file
        files = {}
        for c, i, (reads, w) in plan:
            op, dst, srcs = ins[i][1]
            if c + w != t:
                continue
            if is_bank(dst):
                stores[i] = result[i]
                continue
            f, k = entry(dst)
            files.setdefault("SRF" if f.startswith("SRF") else f, []).append((i, f, k))
        for fam, ws in files.items():
            if len(ws) == 1:
                i, f, k = ws[0]
                regs[f"{f}[{k}]"] = result[i]
                continue
            # one write: index and source select ORed bit by bit
            idx, sel = 0, 0
            for i, f, k in ws:
                op, dst, srcs = ins[i][1]
                if op == "MOV":
                    src = "EVEN_BANK" if is_bank(srcs[0]) else entry(srcs[0])[0][:3]
                else:
                    src = "FPU"
                idx |= k
                sel |= SELECT[src]
            assert fam == "GRF_A" and sel == SELECT["EVEN_BANK"], "only the probed merge is modelled"
            # the even bank's bus: a load's column if one arrives in this cycle, else
            # undriven, which ANEMOS's GRF stores as 0 (probe D23)
            loads = [i for c, i, (_, w) in plan
                     if ins[i][1][0] == "MOV" and is_bank(ins[i][1][2][0]) and c + 1 == t]
            regs[f"GRF_A[{idx}]"] = bank if loads else 0.0
            merged.append((t, fam, [i for i, *_ in ws], idx))
    return regs, got, stores, merged


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


# --- 1. The timing table ----------------------------------------------------
print("1. ANEMOS's timing table (cycles after the instruction's own command)\n")
KINDS = [("MOV from a register, bank store", "MOV GRF_A[0], SRF_M[1]"),
         ("bank load", "MOV GRF_A[0], EVEN_BANK"),
         ("ADD, MUL, register sources", "ADD GRF_A[0], GRF_A[1], GRF_A[1]"),
         ("ADD, MUL with a bank operand", "MUL GRF_A[0], EVEN_BANK, SRF_M[2]"),
         ("MAD, MAC, register sources", "MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]"),
         ("MAD, MAC with a bank operand", "MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_A[2]")]
print(f"   {'kind':32} {'sources':>8} {'addend/acc':>11} {'write':>6}")
for name, text in KINDS:
    reads, w = timing(parse(text))
    src = sorted({dc for dc, _, _, role in reads if role.startswith("src")})
    late = sorted({dc for dc, _, _, role in reads if role in ("addend", "acc")})
    print(f"   {name:32} {','.join(map(str, src)) or '-':>8} {','.join(map(str, late)) or '-':>11} {w:>6}")
mac = timing(parse("MAC GRF_B[1], EVEN_BANK, SRF_M[0]"))
check(mac[1] == 3 and (2, ("GRF_B", 1), "GRF_B[1]", "acc") in mac[0],
      "MAC with a bank operand: accumulator read at 2, write at 3, as MAD")
print()

# --- 2. D22: GRF_B port 1 and the MAC accumulator ---------------------------
print("2. D22: MAC GRF_B[1], then MOV ODD_BANK, GRF_B[2] d commands later (GRF_B[k] = k + 1)\n")
D22 = {("RF", 1): (3, 3), ("RF", 2): (2, 1), ("RF", 3): (2, 1),
       ("bank", 1): (2, 1), ("bank", 2): (3, 3), ("bank", 3): (2, 1)}
init = {f"GRF_B[{k}]": k + 1.0 for k in range(8)} | {"GRF_A[0]": 1.0, "SRF_M[0]": 1.0}
for (kind, d), want in D22.items():
    mac = "MAC GRF_B[1], GRF_A[0], SRF_M[0]" if kind == "RF" else "MAC GRF_B[1], EVEN_BANK, SRF_M[0]"
    _, got, _, _ = anemos([(0, mac), (d, "MOV ODD_BANK, GRF_B[2]")], init, bank=1.0)
    pred = (entry(got[1]["src"][0])[1], entry(got[0]["acc"][0])[1])
    check(pred == want, f"{kind:4} MAC, reader at d = {d}: (reader's index, MAC's accumulator index) "
                        f"model {pred}, ANEMOS {want}")
print()

# --- 3. D26: SRF and GRF_A port reads shared with the next command ----------
print("3. D26: a delayed operand read and the next command's read of the same port\n"
      "   (GRF_A[i] = i + 1, SRF_M[i] = 2^(i+1), SRF_A[i] = -2^(i+1), bank 1.0; one command per cycle)\n")
init = ({f"GRF_A[{i}]": i + 1.0 for i in range(8)} | {f"SRF_M[{i}]": 2.0 ** (i + 1) for i in range(8)}
        | {f"SRF_A[{i}]": -(2.0 ** (i + 1)) for i in range(8)})
D26 = [("MUL GRF_A[0], EVEN_BANK, SRF_M[2]", "MOV GRF_A[5], SRF_M[1]", (16.0, 16.0)),
       ("MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]", "MOV GRF_A[5], SRF_M[1]", (0.0, -16.0)),
       ("ADD GRF_A[0], GRF_A[1], EVEN_BANK", "MOV GRF_A[5], GRF_A[2]", (5.0, 4.0))]
for a, b, want in D26:
    regs, _, _, _ = anemos([(0, a), (1, b)], init, bank=1.0)
    own, _, _, _ = anemos([(0, a), (9, b)], init, bank=1.0)
    pred = (regs["GRF_A[0]"], regs["GRF_A[5]"])
    check(pred == want, f"{a}; {b}: model {pred}, ANEMOS {want} "
                        f"(own entries {own['GRF_A[0]']}, {own['GRF_A[5]']})")
print()

# --- 4. D15: MAD with a bank SRC0 and SRC1 = GRF_B --------------------------
print("4. D15: MAD GRF_B[1], EVEN_BANK, GRF_B[3], SRF_A[3] (GRF_B[k] = k + 1, bank 1.0, SRF_A[3] = 0)\n")
init = {f"GRF_B[{k}]": k + 1.0 for k in range(8)} | {f"GRF_A[{k}]": 0.0 for k in range(8)} | {"SRF_A[3]": 0.0}
MAD = "MAD GRF_B[1], EVEN_BANK, GRF_B[3], SRF_A[3]"
ADD5, ADD6 = "ADD GRF_A[7], GRF_A[0], GRF_B[5]", "ADD GRF_A[7], GRF_A[0], GRF_B[6]"
for name, prog, want in (("(a) alone", [(1, MAD)], 0x3C00),
                         ("(b) next command reads GRF_B[5] through port 2", [(1, MAD), (2, ADD5)], 0x4600),
                         ("(c) previous command read GRF_B[6] through port 2", [(0, ADD6), (1, MAD)], 0x3C00)):
    regs, got, _, _ = anemos(prog, init, bank=1.0)
    m = 0 if prog[0][1] == MAD else 1
    pred = bits(regs["GRF_B[1]"])
    check(pred == want, f"{name}: reads {got[m]['src1'][0]}, GRF_B[1] <- model 0x{pred:04X}, ANEMOS 0x{want:04X}")
print()

# --- 5. D23: MOV GRF_A[0], SRF_M[1] d commands after a producer of GRF_A[0] --
print("5. D23: a producer of GRF_A[0], then MOV GRF_A[0], SRF_M[1] d commands later\n"
      "   (GRF_A[0] = -3, GRF_A[1] = 0.5, SRF_M[1] = 7, SRF_M[2] = 4, SRF_A[2] = 0.25,\n"
      "    SRF_M[3] = 8, SRF_A[3] = 16, bank 0.75; NOP 1 commands in between)\n")
init = {"GRF_A[0]": -3.0, "GRF_A[1]": 0.5, "SRF_M[1]": 7.0, "SRF_M[2]": 4.0, "SRF_A[2]": 0.25,
        "SRF_M[3]": 8.0, "SRF_A[3]": 16.0}
D23 = [("MOV GRF_A[0], EVEN_BANK", [0x3A00, 0x4700, 0x4700, 0x4700]),
       ("ADD GRF_A[0], GRF_A[1], GRF_A[1]", [0x0000, 0x4700, 0x4700, 0x4700]),
       ("ADD GRF_A[0], EVEN_BANK, GRF_A[1]", [0x3D00, 0x0000, 0x4700, 0x4700]),
       ("MUL GRF_A[0], GRF_A[1], SRF_M[2]", [0x0000, 0x4700, 0x4700, 0x4700]),
       ("MUL GRF_A[0], EVEN_BANK, SRF_M[2]", [0x4600, 0x0000, 0x4700, 0x4700]),
       ("MAD GRF_A[0], GRF_A[1], SRF_M[2], SRF_A[2]", [0x4C80, 0x0000, 0x4700, 0x4700]),
       ("MAD GRF_A[0], EVEN_BANK, SRF_M[2], SRF_A[2]", [0x4640, 0x4CC0, 0x0000, 0x4700])]
print(f"   {'producer':45} {'L':>2}  d=1    d=2    d=3    d=4   (model; * = differs from ANEMOS)")
bad = 0
for text, want in D23:
    L = timing(parse(text))[1]
    row = []
    for d, w in zip((1, 2, 3, 4), want):
        regs, _, _, _ = anemos([(0, text), (d, "MOV GRF_A[0], SRF_M[1]")], init, bank=0.75)
        p = bits(regs["GRF_A[0]"])
        bad += p != w
        row.append(f"0x{p:04X}" + ("*" if p != w else " "))
    print(f"   {text:45} {L:>2}  " + " ".join(row))
check(bad == 0, f"D23: all 28 cells as ANEMOS ({bad} differ)")
print("   0x4700 = the MOV's 7.0, in order; 0x0000 = the two writes merged into one from the undriven\n"
      "   even bank bus (d = L); the producer's own value (0x3A00 load, 0x3D00 ADD bank) = out of order\n"
      "   or, for the load, the merged write taking the bank bus; 0x4600, 0x4C80, 0x4640, 0x4CC0 = the\n"
      "   producer computed with an SRF entry ORed with the MOV's read (section 3), and landing last\n")

# --- 6. Cases H, H' and I of the theory of operation ------------------------
print("6. Cases H, H' and I: bankside ([TOP-PIPE-1], every write in S5) against ANEMOS's timing\n"
      "   (GRF_A[0] = 0.125, GRF_A[1] = 0.5, SRF_M[1] = 2.0, bank 0.75; one command per cycle from cycle 1)\n")
init = {"GRF_A[0]": 0.125, "GRF_A[1]": 0.5, "SRF_M[1]": 2.0}


def in_order(prog, regs, bank):
    regs = dict(regs)
    for _, text in prog:
        op, dst, srcs = parse(text)
        v = [bank if is_bank(s) else regs[s] for s in srcs]
        regs[dst] = {"MOV": lambda: v[0], "ADD": lambda: v[0] + v[1], "MUL": lambda: v[0] * v[1]}[op]()
    return regs


CASES = [("H", [(1, "ADD GRF_A[0], GRF_A[1], GRF_A[1]"), (2, "MOV GRF_A[0], SRF_M[1]")]),
         ("H'", [(1, "ADD GRF_A[0], EVEN_BANK, GRF_A[1]"), (2, "MOV GRF_A[0], SRF_M[1]")]),
         ("I", [(1, "ADD GRF_A[0], GRF_A[1], GRF_A[1]"), (2, "MOV GRF_A[1], SRF_M[1]")])]
out = {}
for name, prog in CASES:
    print(f"   Case {name}:")
    for c, text in prog:
        L = timing(parse(text))[1]
        print(f"     cycle {c}: {text:36} bankside writes in cycle {c + 4} (S5); ANEMOS in cycle {c + L} (L = {L})")
    ref = in_order(prog, init, 0.75)
    regs, _, _, merged = anemos(prog, init, bank=0.75)
    for t, fam, who, idx in merged:
        print(f"     ANEMOS: the writes of cycle {t} to {fam} merge into one write of {fam}[{idx}] "
              f"from the even bank bus (undriven: 0)")
    print(f"     GRF_A[0], GRF_A[1]: in order (= bankside) {ref['GRF_A[0]']}, {ref['GRF_A[1]']}; "
          f"ANEMOS {regs['GRF_A[0]']}, {regs['GRF_A[1]']}\n")
    out[name] = (ref, regs, merged)
check(out["H"][1]["GRF_A[0]"] == 0.0 and out["H"][0]["GRF_A[0]"] == 2.0,
      "case H: bankside 2.0, ANEMOS 0.0 (measured: D23 ADD, d = 1, 0x0000)")
check(out["H'"][1]["GRF_A[0]"] == 1.25 and out["H'"][0]["GRF_A[0]"] == 2.0,
      "case H': bankside 2.0, ANEMOS 1.25, the ADD's value landing last (measured: D23 ADD bank, d = 1)")
check(out["I"][2] == [(2, "GRF_A", [0, 1], 1)] and out["I"][1]["GRF_A[1]"] == 0.0
      and out["I"][1]["GRF_A[0]"] == 0.125,
      "case I: bankside writes GRF_A[0] and GRF_A[1] in cycles 5 and 6; ANEMOS makes one write of "
      "GRF_A[0 | 1] = GRF_A[1] <- 0 (predicted by the rule; not probed)")

# --- 7. Reads against older and younger writes (#118, #158) ----------------
print("\n7. A read sees the entry as stored at the start of its cycle: the writes that landed in\n"
      "   earlier cycles, older or younger, and not the one landing in its own cycle (probe D21)\n"
      "   (the programs of #118's test_runner_read_write_cycles; one command per cycle from cycle 0,\n"
      "    a NOP n takes the next n cycles, bank 1.0)\n")
MACB = "MAC GRF_B[0], EVEN_BANK, SRF_M[0]"
RW = [("back-to-back MACs", [(0, MACB), (1, MACB), (5, "MOV ODD_BANK, GRF_B[0]")],
       {"GRF_B[0]": 1.0, "SRF_M[0]": 1.0}, 0x4000, 0x4200),
      ("MACs one command apart", [(0, MACB), (2, MACB), (6, "MOV ODD_BANK, GRF_B[0]")],
       {"GRF_B[0]": 1.0, "SRF_M[0]": 1.0}, 0x4200, 0x4200),
      ("MAD, then MOV into its addend", [(0, "MAD GRF_A[0], EVEN_BANK, GRF_A[1], SRF_A[1]"),
                                         (1, "MOV SRF_A[1], GRF_B[2]"), (5, "MOV EVEN_BANK, GRF_A[0]")],
       {"GRF_A[1]": 1.0, "SRF_A[1]": 1.0, "GRF_B[2]": 8.0}, 0x4880, 0x4000)]


def in_order_store(prog, regs, bank):
    regs = dict(regs)
    for _, text in prog:
        op, dst, srcs = parse(text)
        v = [bank if is_bank(s) else regs[s] for s in srcs]
        if op == "MAC":
            r = regs[dst] + v[0] * v[1]
        elif op == "MAD":
            r = v[0] * v[1] + v[2]
        else:
            r = v[0]
        if is_bank(dst):
            return r
        regs[dst] = r


for name, prog, regs0, want, ours in RW:
    print(f"   {name}:")
    for c, text in prog:
        reads, w = timing(parse(text))
        rd = ", ".join(f"{opnd} at {c + dc}" for dc, _, opnd, _ in reads)
        op = parse(text)[0]
        bs = f"S2 reads at {c + 1}" + (f", accumulator at {c + 3}" if op == "MAC" else "")
        print(f"     cycle {c}: {text:45} ANEMOS: reads {rd}; writes at {c + w}")
        print(f"     {'':54} bankside: {bs}; writes at {c + 4}")
    _, got, stores, _ = anemos(prog, regs0, bank=1.0)
    a = bits(stores[len(prog) - 1])
    b = bits(in_order_store(prog, regs0, 1.0))
    check(a == want and b == ours,
          f"{name}: ANEMOS stores model 0x{a:04X}, measured 0x{want:04X}; "
          f"bankside (program order, [TOP-HAZ-2]) 0x{b:04X}")

# Every pair that can read against a write out of program order, at bankside's own distances
# (a translated kernel keeps them: a source 3 or more commands after its producer, [TOP-HAZ-3];
# a MAC accumulator 1 or more, [TOP-HAZ-4]). One instruction per kind, as in section 1.
print("\n   Which pairs, by the table, at bankside's distances (d = commands between the two):")
WRITERS = [(name, timing(parse(text))[1]) for name, text in KINDS]
READS = [("a source of " + name, dc, 3) for name, text in KINDS
         for dc in sorted({dc for dc, _, _, role in timing(parse(text))[0] if role.startswith("src")})]
READS += [("MAD's addend, register sources", 1, 3), ("MAD's addend, bank operand", 2, 3),
          ("MAC's accumulator, register sources", 1, 1), ("MAC's accumulator, bank operand", 2, 1)]
early, late = [], []
for rname, r, dmin in READS:
    for wname, L in WRITERS:
        for d in range(dmin, 5):          # older writer d commands before the reader
            if d + r <= L:
                early.append((rname, wname, d))
        for d in range(1, 5):             # younger writer d commands after the reader
            if d + L < r:
                late.append((rname, wname, d))
for rname, wname, d in early:
    print(f"     early: {rname:44} reads in or before the cycle {wname} writes, d = {d}")
for rname, wname, d in late:
    print(f"     late:  {rname:44} reads after {wname} wrote, d = {d}")
check(early == [("a source of MOV from a register, bank store", "MAD, MAC with a bank operand", 3),
                ("a source of ADD, MUL, register sources", "MAD, MAC with a bank operand", 3),
                ("a source of MAD, MAC, register sources", "MAD, MAC with a bank operand", 3),
                ("MAC's accumulator, register sources", "ADD, MUL with a bank operand", 1),
                ("MAC's accumulator, register sources", "MAD, MAC, register sources", 1),
                ("MAC's accumulator, register sources", "MAD, MAC with a bank operand", 1),
                ("MAC's accumulator, register sources", "MAD, MAC with a bank operand", 2),
                ("MAC's accumulator, bank operand", "MAD, MAC with a bank operand", 1)],
      "early reads: a register-source read 3 commands after a MAD or MAC with a bank operand; "
      "a MAC accumulator 1 command after a 2- or 3-cycle producer, 2 after a 3-cycle one")
check(late == [("MAD's addend, bank operand", "MOV from a register, bank store", 1),
               ("MAC's accumulator, bank operand", "MOV from a register, bank store", 1)],
      "late reads: only a read at 2 (MAD's addend, MAC's accumulator, bank operand) "
      "against a MOV from a register on the next command")

if failures:
    print("\nFAIL:", *failures, sep="\n  ")
    sys.exit(1)
print("\nok   all checks pass")
