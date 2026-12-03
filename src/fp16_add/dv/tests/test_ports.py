"""test_ports: [FADD-1] and [FADD-9], what a test can see of the ports.

`a`, `b` and `s` exist and are 16 bits wide; no toplevel handle has a clock,
reset, enable, subtract, rounding-mode or flag name. cocotb can't tell a
port's direction or a port from an internal signal, so `opendv lint
fp16_add_wide` is the real check of the port list (testplan, "Harness").
Constant handles (a parameter or a localparam look alike) are logged for
design review. One vector, worked case #1.

`sub` is not in the list, although the testplan's list has it: the spec's
own informative structure names an internal signal *sub* ("One way to
compute it", step 1: the signs differ), so a handle `sub` says nothing about
the ports, and failing on it would fail a design that meets the spec. A
`sub` input port is caught by the lint check, which the ports page shows on
a stub. (Found in #87; the testplan's list is corrected in its own issue.)
"""
import cocotb
import numpy as np

from fadd import u16
from harness import apply_single, check, start

TARGET, TEST = "fp16_add", "test_ports"
FORBIDDEN = ["clk", "clock", "rst", "rst_n", "reset", "en", "enable", "subtract",
             "op", "mode", "rm", "round_mode", "flags", "invalid", "overflow",
             "underflow", "inexact"]


@cocotb.test()
async def test_ports(dut):
    start(dut, TARGET, TEST)
    for name in ("a", "b", "s"):
        assert hasattr(dut, name), f"[FADD-1] no handle '{name}'"
        width = len(getattr(dut, name))
        assert width == 16, f"[FADD-1] '{name}' is {width} bits, not 16"
    present = [n for n in FORBIDDEN if hasattr(dut, n)]
    assert not present, f"[FADD-1], [FADD-9]: handles {present} exist"
    consts = sorted(h._name for h in dut if getattr(h, "is_const", False))
    dut._log.info("constant handles (a parameter or a localparam; for design "
                  "review): %s", consts or "none")
    a, b = u16([0x3C00]), u16([0x3C00])
    s = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, s, what="worked case #1")
    assert np.all(s == 0x4000)
