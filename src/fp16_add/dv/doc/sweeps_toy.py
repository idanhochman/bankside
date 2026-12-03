"""The sweeps page's toy example (review page sweeps.md). Owner: DV.

The sweep's stimulus floors (stimulus.sweep_shares), computed as test_sweep
computes them before its first vector: on its real draws (seed 1), and on
uniform draws over all 2^32 pairs with no class weights and no constructed
pairs, which trip the floors. No RTL. Run from the repo root:

    .venv/bin/python src/fp16_add/dv/doc/sweeps_toy.py
"""
import numpy as np

import toy_path  # noqa: F401
import stimulus as st
from fadd import f32_inexact, model, u16

N = 1 << 18
for name, (a, b) in [
        ("test_sweep's draws, seed 1", st.sweep_pairs(np.random.default_rng(1), N)),
        ("uniform draws, seed 1", tuple(u16(x) for x in
                                        np.random.default_rng(1).integers(0, 0x10000, (2, N))))]:
    r = model(a, b)
    shares = st.sweep_shares(a, b, r.s, r.tie, f32_inexact(a, b))
    low = [f"{n} {s:.3%} < {m:.2%}" for n, s, m in shares if s < m]
    print(f"{name}: {N} pairs")
    print("   " + ", ".join(f"{n} {s:.2%}" for n, s, _ in shares))
    print("   " + ("FAIL: the sweep's stimulus misses its floors: " + ", ".join(low)
                   if low else "every floor met"))
