"""VER-2 on directed kernels: the reference model against ANEMOS (#119).
Owner: DV. Marker `anemos`: the tests need the local ANEMOS build
(src/top/dv/anemos/fetch_build.sh) and skip themselves without it, so CI
runs none of them.

Plan: src/top/dv/unit_testplan.md, "test_vs_anemos.py". The kernels are
anemos_kernels.py's, their data drawn from the seed. Each kernel that
translates runs on the model (compare.run_model: the cycle-level model
with lane masks on its bankside stream) and on ANEMOS (anemos_runner),
and the bank writes are compared in order (compare.compare): equal on
every unmarked lane, a NaN against any NaN ([TOP-FP-6]), 0x0000 against
0x8000 ([TOP-FP-5]). The expected marks of the masked kernels come from
the kernels' data by the VER-2 table's rows (anemos_kernels), not from
masks.py.

A session summary (the counts the VER-2 item asks for: kernels run, agreed,
masked lanes, exclusions by reason) is printed at the end, with `-s`:

    .venv/bin/python -m pytest src/top/dv/unit/test_vs_anemos.py --seed 1 -s
"""
import pytest

import anemos_runner as ar
import anemos_translate as at
import compare as cp
from anemos_kernels import KERNELS, by_group

OK, WHY = ar.available()
pytestmark = [pytest.mark.anemos, pytest.mark.skipif(not OK, reason=WHY)]

TIMEOUT = 5.0             # seconds; the directed kernels take well under 1 s on ANEMOS

SUMMARY = {"report": at.Exclusions(), "agree": 0, "masked": 0, "masked_differ": 0, "nan": 0, "zero": 0,
           "writes": 0, "rows": []}


def _run(name, rng):
    d = KERNELS[name]
    k = d.build(rng)
    tr = at.translate(k, rng)
    SUMMARY["report"].add_translation(tr)
    if not tr.ok:
        SUMMARY["rows"].append((name, d.group, "not translated", "; ".join(r.key for r in tr.reasons)))
        return d, k, tr, None
    res = cp.vs_anemos(tr, timeout=TIMEOUT)
    if res.cmp is not None:
        c = res.cmp
        SUMMARY["rows"].append((name, d.group, res.status, f"{c.writes} writes, {c.masked_lanes} marked "
                                f"({c.masked_differ} differ), {c.nan_lanes} NaN, {c.zero_sign_lanes} zero"))
    else:
        SUMMARY["rows"].append((name, d.group, res.status, res.reason.detail if res.reason else res.message))
    if res.status == "excluded":
        SUMMARY["report"].add(tr.name, res.reason)
    if res.cmp is not None:
        c = res.cmp
        SUMMARY["agree"] += res.status == "agree"
        SUMMARY["masked"] += c.masked_lanes
        SUMMARY["masked_differ"] += c.masked_differ
        SUMMARY["nan"] += c.nan_lanes
        SUMMARY["zero"] += c.zero_sign_lanes
        SUMMARY["writes"] += c.writes
    return d, k, tr, res


def _agree(name, res, tr):
    assert tr.ok, [str(r) for r in tr.reasons]
    assert res.status == "agree", f"{name}: {res.status} {res.message} " + \
        ("; ".join(res.cmp.mismatches[:5]) if res.cmp else "")


@pytest.mark.parametrize("name", by_group("instr"))
def test_anemos_instr(name, rng):
    """One directed kernel per instruction (MOV in each pair kind, ADD,
    MUL, MAD, MAC in their operand kinds, NOP, JUMP, EXIT, -0 and NaN
    results of ADD): ANEMOS's bank writes equal the model's, NaN as a
    class, and nothing is marked."""
    d, k, tr, res = _run(name, rng)
    _agree(name, res, tr)
    assert res.cmp.masked_lanes == 0
    assert len(res.model_writes) >= 1


@pytest.mark.parametrize("name", by_group("vector"))
def test_anemos_vectors(name, rng):
    """Small vector kernels on random data: add, multiply, ReLU, scale and
    bias over a few columns in a loop, and a GEMV partial sum."""
    d, k, tr, res = _run(name, rng)
    _agree(name, res, tr)
    assert res.cmp.masked_lanes == 0


@pytest.mark.parametrize("name", by_group("masked"))
def test_anemos_masked(name, rng):
    """Kernels that hit the ReLU differences and carry the marks through
    ADD, MAD's addend, MAC's accumulator, an SRF broadcast and the bank:
    the model's marks are the ones the VER-2 rows give for the kernel's
    data, write by write; the unmarked lanes agree; and on some marked lane
    ANEMOS does differ (the mark is needed)."""
    d, k, tr, res = _run(name, rng)
    _agree(name, res, tr)
    assert [w.mask for w in res.model_writes] == d.masks(k)
    assert res.cmp.masked_lanes == sum(bin(m).count("1") for m in d.masks(k))
    if res.cmp.masked_lanes:
        assert res.cmp.masked_differ > 0


@pytest.mark.parametrize("name", by_group("nan"))
def test_anemos_nan(name, rng):
    """NaN kernels ANEMOS doesn't finish: each hits the time limit and is
    excluded as `nan-timeout`, with the model's verdict naming the case."""
    d, k, tr, res = _run(name, rng)
    assert tr.ok
    assert res.status == "excluded" and res.reason.key == "nan-timeout", (res.status, res.message)


@pytest.mark.parametrize("name", by_group("excluded"))
def test_anemos_excluded(name, rng):
    """Kernels the translator must refuse are reported by name with their
    reason, and never run."""
    d, k, tr, res = _run(name, rng)
    assert not tr.ok and d.expect in {r.key for r in tr.reasons}, [str(r) for r in tr.reasons]


def test_anemos_summary():
    """Runs last (file order): every directed kernel was given to the
    report, and the counts are printed."""
    rep = SUMMARY["report"]
    if len(rep.kernels) != len(KERNELS):
        pytest.skip("only part of the file ran: no summary")
    print("\n" + summary_text(SUMMARY))
    assert len(rep.kept) == len(KERNELS) - len(by_group("excluded")) - len(by_group("nan"))


def summary_text(s):
    rep = s["report"]
    ran = len(KERNELS) - len(by_group("excluded"))
    lines = [f"VER-2 directed kernels: {len(KERNELS)} given, {ran} translated and run, "
             f"{s['agree']} agree, {len(rep.excluded)} excluded",
             f"bank writes compared: {s['writes']}; marked lanes: {s['masked']} "
             f"(of them {s['masked_differ']} differ); lanes equal as NaNs only: {s['nan']}; "
             f"as zeros only (0x0000 against 0x8000): {s['zero']}",
             "per kernel:"]
    lines += [f"  {n:20s} {g:8s} {st:14s} {what}" for n, g, st, what in s["rows"]]
    lines.append(rep.text())
    return "\n".join(lines)
