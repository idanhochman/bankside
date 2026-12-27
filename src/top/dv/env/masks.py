"""Per-lane masks of the VER-2 comparison: where each mark is set and how it
travels. Owner: DV. Task #119.

Written from the system testplan's masks paragraph and the rows of the
intended-differences table it names (src/top/dv/README.md, "ANEMOS kernel
translation (VER-2)"), which follow the theory of operation's "ReLU
compared" and [TOP-ISA-30]:

- **Where a mark is set** (only `MOV(RELU)`):
  - into a GRF ([TOP-FP-8]): the lanes whose ReLU input is 0xFC01 to 0xFFFF,
    the NaNs with the sign bit set (1023 patterns). Not 0x8000: ANEMOS's
    model writes every -0 lane to the bank as +0, so that difference is
    handled by the comparison (0x0000 and 0x8000 equal), not by a mark (#147);
  - into an SRF or a bank ([TOP-ISA-30]: ANEMOS ignores R there): the lanes
    whose input has the sign bit set; for GRF -> SRF, lane 0's
    ([TOP-ISA-29]).
- **How a mark travels**: a lane-wise operation with a marked operand lane
  gives a marked result lane (ADD, MUL, MAD, MAC, the accumulator included);
  a GRF -> SRF move takes lane 0's mark; an SRF broadcast of a marked entry
  marks all 16 lanes (an ADD, MUL or MAC source, MAD's addend, MOV into a
  GRF); a bank store keeps the marks with the column, and a load brings
  them back (bank.py); a write of an unmarked value clears them.

A mark is a 16-bit int for a 16-lane value (bit l for lane l) and 0 or 1
for an SRF value. The values the rules look at are the model's own
(16-lane uint16 arrays, or an int for an SRF), as model_core's stages give
them.
"""
import numpy as np

import fp16_lane as fp

ALL = (1 << fp.LANES) - 1
RELU_GRF_LO, RELU_GRF_HI = 0xFC01, 0xFFFF      # [TOP-FP-8] row: the NaNs with the sign bit set


def bits(cond) -> int:
    """A 16-lane boolean array as a 16-bit mark."""
    return sum(1 << l for l, c in enumerate(np.asarray(cond).ravel()) if c)


def wide(mark, kind) -> int:
    """A source's mark as 16 lanes: an SRF mark is broadcast
    ([TOP-ISA-11]); a GRF's or the bank's is its own."""
    if kind == "srf":
        return ALL if mark else 0
    return mark & ALL


def relu_marks(v, dst_kind) -> int:
    """The marks a `MOV(RELU)` sets, from its input `v` (16 lanes, or one
    SRF value or lane 0 for an SRF destination)."""
    if dst_kind == "srf":
        return int(int(v) & fp.SIGN != 0)
    x = fp.u16(v)
    if dst_kind == "grf":
        return bits((x >= RELU_GRF_LO) & (x <= RELU_GRF_HI))
    return bits((x & fp.SIGN) != 0)                       # a bank


def result_mark(op, vals, marks, acc_mark=0) -> int:
    """The marks of `op`'s result. `vals` and `marks`: the S2 values and
    marks of `op.srcs`, in order; `acc_mark`: MAC's accumulator's (S4)."""
    if op.name in ("MOV", "FILL"):
        src, m = op.srcs[0], marks[0]
        v = vals[0]
        if op.dst.kind == "srf":
            # [TOP-ISA-29]: GRF -> SRF takes lane 0, and its mark.
            mark = m if src.kind == "srf" else m & 1
            lane0 = v if isinstance(v, int) else int(v[0])
            return mark | (relu_marks(lane0, "srf") if op.relu else 0)
        mark = wide(m, src.kind)
        if op.relu:
            vec = fp.broadcast(v) if isinstance(v, int) else v
            mark |= relu_marks(vec, op.dst.kind)
        return mark
    mark = 0
    for s, m in zip(op.srcs, marks):                      # src0, src1, MAD's addend
        mark |= wide(m, s.kind)
    if op.name == "MAC":
        mark |= acc_mark & ALL
    return mark
