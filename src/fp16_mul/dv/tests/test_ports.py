"""test_ports: [FMUL-1] and [FMUL-9], what a test can see of the ports.

`a`, `b` and `p` exist and are 16 bits wide; no toplevel handle has a clock,
reset, enable or flag name. cocotb can't tell a port's direction or a port
from an internal signal, so `opendv lint fp16_mul_wide` is the real check of
the port list (testplan, "Harness"). Constant handles (a parameter or a
localparam look alike) are logged for design review. One vector, #1.
"""
import cocotb
import numpy as np

from harness import apply_single, check, start
from fp16 import u16

TARGET, TEST = "fp16_mul", "test_ports"
FORBIDDEN = ["clk", "clock", "rst", "rst_n", "reset", "en", "enable", "flags",
             "invalid", "overflow", "underflow", "inexact"]


@cocotb.test()
async def test_ports(dut):
    start(dut, TARGET, TEST)
    for name in ("a", "b", "p"):
        assert hasattr(dut, name), f"[FMUL-1] no handle '{name}'"
        width = len(getattr(dut, name))
        assert width == 16, f"[FMUL-1] '{name}' is {width} bits, not 16"
    present = [n for n in FORBIDDEN if hasattr(dut, n)]
    assert not present, f"[FMUL-1], [FMUL-9]: handles {present} exist"
    consts = sorted(h._name for h in dut if getattr(h, "is_const", False))
    dut._log.info("constant handles (a parameter or a localparam; for design "
                  "review): %s", consts or "none")
    a, b = u16([0x3C00]), u16([0x3C00])
    p = await apply_single(dut, a, b)
    check(dut, TARGET, TEST, a, b, p, what="worked case #1")
    assert np.all(p == 0x3C00)
