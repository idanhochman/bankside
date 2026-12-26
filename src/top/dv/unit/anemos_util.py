"""Helpers of the ANEMOS translator and runner tests. Owner: DV.

- `enc(text)`: one instruction in the guide's syntax, in ANEMOS's layout, by
  the probes' encoder (probe_lib.word), not by the translator's code;
- `regs_all(rng)`: host loads of every GRF and SRF entry, finite values;
- `kernel(name, lines, ...)`: a Kernel from lines, every entry loaded;
- `random_kernel(rng, name)`: a random ANEMOS kernel (straight or one loop)
  with random NOP gaps, the source of the random tests;
- `ctrl_run(words, n)`: ANEMOS's control flow by the probes' own model
  (probe_lib/ctrl_model.py, written from the guide's ANEMOS sentences);
- `bank_rules(words, triggers)`: [TOP-HAZ-6] along a bankside stream,
  decoded here from the words and the triggers, independent of the
  translator's code.
"""
import sys
from pathlib import Path

import isa
import anemos_translate as at

PROBES = Path(__file__).resolve().parents[1] / "anemos" / "probes"
if str(PROBES) not in sys.path:
    sys.path.insert(0, str(PROBES))
import ctrl_model  # noqa: E402
import probe_lib   # noqa: E402

GRFS, SRFS = ("GRF_A", "GRF_B"), ("SRF_M", "SRF_A")


def enc(text):
    return probe_lib.word(text)


def finite(rng):
    """A finite FP16 value, 0.125 to under 8 in magnitude."""
    return (rng.getrandbits(1) << 15) | (rng.randint(12, 17) << 10) | rng.getrandbits(10)


def regs_all(rng):
    regs = {}
    for f in GRFS:
        for i in range(8):
            regs[(f, i)] = [finite(rng) for _ in range(16)]
    for f in SRFS:
        for i in range(8):
            regs[(f, i)] = finite(rng)
    return regs


def kernel(name, lines, rng=None, regs=None, **kw):
    import random
    rng = rng or random.Random(name)
    words = [enc(l) for l in (x.split(";")[0].strip() for x in lines) if l]
    return at.Kernel(name, words, regs_all(rng) if regs is None else regs, **kw)


def _operand(rng, name, idx=None, nidx=8):
    if isa.is_bank(name):
        return name
    return f"{name}[{rng.randrange(nidx) if idx is None else idx}]"


def random_instr(rng, nidx=8):
    """A random legal bankside instruction (no FILL), in the guide's syntax,
    indices from 0 to nidx - 1 (fewer: more dependences)."""
    op = rng.choice(["MOV", "MOV", "ADD", "MUL", "MAD", "MAC"])
    combo = rng.choice(isa.legal_combinations(op))
    relu = "(RELU)" if op == "MOV" and rng.random() < 0.2 else ""
    if op == "MAD":
        j = rng.randrange(nidx)
        s1 = _operand(rng, combo["src1"], j)
        return f"MAD {_operand(rng, combo['dst'], nidx=nidx)}, {_operand(rng, combo['src0'], nidx=nidx)}, {s1}, SRF_A[{j}]"
    ops = [_operand(rng, combo[f], nidx=nidx) for f in ("dst", "src0", "src1") if f in combo]
    return f"{op}{relu} " + ", ".join(ops)


def random_kernel(rng, name, n=None, loop=None, gaps=(0, 0, 1, 2, 3)):
    """Random ANEMOS kernel: n instructions, each followed by a random
    `NOP g` (none for g = 0), optionally all in one loop (JUMP back to the
    first, IMM1 1 to 3), then EXIT. Every register entry is loaded."""
    n = n or rng.randint(1, 6)
    loop = rng.random() < 0.4 if loop is None else loop
    lines = []
    for _ in range(n):
        lines.append(random_instr(rng))
        g = rng.choice(gaps)
        if g:
            lines.append(f"NOP {g}")
    if loop:
        lines.append(f"JUMP -{len(lines)}, {rng.randint(1, 3)}")
    lines.append("EXIT")
    return kernel(name, lines, rng)


def with_pool(k, tr, rng, rows=2, cols=2):
    """The same kernel with its addresses drawn from a small pool, so that
    stores and reads meet (needs the translation's address count)."""
    return at.Kernel(k.name, k.words, k.regs, k.bank,
                     [(rng.randrange(rows), rng.randrange(cols)) for _ in tr.addresses])


def ctrl_run(words, n):
    """ANEMOS's control flow by the probes' model: per command, (pc, word,
    executed)."""
    steps, _ = ctrl_model.predict(dict(enumerate(words)), list(range(n)))
    return [(s.pc, s.word, s.executed) for s in steps]


def _bank_ops(word):
    """(bank read sel, bank store sel) of a bankside word, from isa.decode."""
    d = isa.decode(word)
    if d.name not in ("MOV", "ADD", "MUL", "MAD", "MAC"):
        return None, None
    rd = [d.ops[f] for f in ("src0", "src1") if f in d.ops and isa.is_bank(d.ops[f])]
    st = d.ops["dst"] if isa.is_bank(d.ops["dst"]) else None
    return (isa.BANKS.index(rd[0]) if rd else None), (isa.BANKS.index(st) if st else None)


def bank_rules(words, triggers):
    """[TOP-HAZ-6] breaks along a bankside stream: (slot, distance) of each
    read of a (bank, row, column) fewer than 4 slots after a store to it."""
    out, stores = [], {}
    for slot, t in enumerate(triggers):
        rd, st = _bank_ops(words[t.pc])
        if rd is not None and (rd, t.row, t.col) in stores and slot - stores[(rd, t.row, t.col)] < 4:
            out.append((slot, slot - stores[(rd, t.row, t.col)]))
        if st is not None:
            stores[(st, t.row, t.col)] = slot
    return out


def tight_kernel(rng, name, n=None, loop=None):
    """A random ANEMOS kernel as tight as ANEMOS's own timing allows: each
    instruction follows the previous one after the smallest gap (no NOP, or
    NOP 1 to 3) with which the kernel so far translates. bankside then
    needs NOPs where its distances ([TOP-HAZ-3], [TOP-HAZ-6]) are longer
    than ANEMOS's, which is what the NOP insertion tests need. May return
    a kernel that doesn't translate (a loop's back edge); callers skip it."""
    import random as _r
    n = n or rng.randint(2, 6)
    loop = rng.random() < 0.5 if loop is None else loop
    regs = regs_all(rng)
    lines = []
    for _ in range(n):
        ins = random_instr(rng, nidx=2)
        for g in range(4):
            trial = lines + ([f"NOP {g}"] if g else []) + [ins]
            if at.translate(kernel(name, trial + ["EXIT"], regs=regs), _r.Random(0)).ok:
                lines = trial
                break
    if not lines:
        lines = ["MOV GRF_A[0], GRF_A[1]"]
    if loop:
        lines.append(f"JUMP -{len(lines)}, {rng.randint(1, 3)}")
    return kernel(name, lines + ["EXIT"], regs=regs)
