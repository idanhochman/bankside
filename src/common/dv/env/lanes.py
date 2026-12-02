"""How the wide target lays pairs out on its 1024 lanes. Owner: DV.

Shared by the fp16 units' wide targets (fp16_mul_wide, fp16_add_wide). Plain
NumPy, no cocotb, so a review page's toy example runs this code as
it is. Lane l of a wide wrapper takes bits [16l+15 : 16l] of each of its
16-bit-per-lane ports (the units' testplans, "Harness").
"""
import numpy as np

from fp16_bits import u16

LANES = 1024


def shuffled(r, *arrays):
    """The arrays in one seeded random order, and the order used."""
    order = r.permutation(len(arrays[0]))
    return [np.asarray(x)[order] for x in arrays] + [order]


def pack(x):
    """LANES uint16 values as one integer, lane l at bits [16l+15 : 16l]."""
    return int.from_bytes(u16(x).astype("<u2").tobytes(), "little")


def unpack(v, lanes=LANES):
    return np.frombuffer(v.to_bytes(2 * lanes, "little"), dtype="<u2").astype(np.uint16)


def steps(a, b):
    """Split the pairs into steps of LANES, the last padded with 0 x 0.
    Yields (packed a, packed b) per step."""
    n = len(a)
    pad = -n % LANES
    pa = np.concatenate([u16(a), np.zeros(pad, dtype=np.uint16)])
    pb = np.concatenate([u16(b), np.zeros(pad, dtype=np.uint16)])
    for lo in range(0, len(pa), LANES):
        yield pack(pa[lo:lo + LANES]), pack(pb[lo:lo + LANES])
