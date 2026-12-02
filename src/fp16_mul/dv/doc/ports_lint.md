# Ports: test_ports and the lint check

Owner: DV. Shows how [FMUL-1]'s port list is checked, and what it can't
catch. Covers: [FMUL-1] (except "no parameters"), [FMUL-9] (`p` the only
output). Testplan: [`../README.md`](../README.md), "Harness" and the
[FMUL-1] row.

All runs on this page are at commit `7a2e941`, on the merged RTL, with
opendv 0.1.4 (Verilator 5.052, cocotb 2.1.0). Commands are from the repo
root.

[FMUL-1]: ../../doc/README.md#ports
[FMUL-9]: ../../doc/README.md#the-result

## Two checks

- **`opendv lint fp16_mul_wide`** is the real check of the port list. The
  wrapper [`../wide/fp16_mul_wide.sv`](../wide/fp16_mul_wide.sv) connects
  each of its 1024 `fp16_mul` instances by name, `.a()`, `.b()` and `.p()`
  only, 16 bits each, and lint runs Verilator `-Wall`, where any warning
  fails. A port more, a port less, or a port of another width or direction
  fails it.
- **`test_ports`** checks what a cocotb test can see: handles `a`, `b` and
  `p` exist and are 16 bits; no handle is named `clk`, `clock`, `rst`,
  `rst_n`, `reset`, `en`, `enable`, `flags`, `invalid`, `overflow`,
  `underflow` or `inexact`; then worked case #1 is applied and checked.
  cocotb also sees internal signals and can't tell a port's direction, so
  this is the weaker check. It logs every constant handle (a parameter or a
  localparam) for design review.

No waveform: lint is not a simulation, and `test_ports` applies one vector
in 1 ns. The same vector path is shown on the [worked-cases
page](worked_cases.md#waveform).

## On the RTL

```
$ src/common/util/opendv lint fp16_mul_wide
fp16_mul_wide: clean  (2 files)
$ src/common/util/opendv run fp16_mul:test_ports --seed 5
PASS  test_ports   seed 5   sim time 1 ns
```

and the log line `constant handles (a parameter or a localparam; for design
review): none`.

## The check can fail

Throwaway stubs in `dv/sim/scratch/` (git-ignored, deleted after), each a
module `fp16_mul` with `p = a ^ b` and one port wrong, linted inside the
real wrapper:

| Stub | `opendv lint` | What Verilator says |
|---|---|---|
| an extra input `clk` | `2 warning(s)`, exit 1 | `PINMISSING: Instance has missing pin: 'clk'` (and `UNUSEDSIGNAL` in the stub) |
| `p` 15 bits | `3 warning(s)`, exit 1 | `WIDTHTRUNC: Output port connection 'p' expects 15 bits on the pin connection, but pin connection's SEL generates 16 bits.` |
| `a` an output | `1 error(s)`, exit 1 | `ASSIGNIN: Assigning to input/const variable: 'a'` |
| the port list right, with a parameter `W` = 16 | `clean`, exit 0 | nothing: **not caught**, as the testplan says |

And the parameter stub under `test_ports`: the log reads `constant handles
(a parameter or a localparam; for design review): ['W']`, so the test does
see a parameter, but it can't tell it from a localparam, which [FMUL-1]
allows. "No parameters" stays uncovered by tests; design review checks it.
(That run then fails at worked case #1, since the stub's `p` is `a ^ b`.)

## Results

| Run | Result |
|---|---|
| `opendv lint fp16_mul_wide`, `opendv lint fp16_mul` on the RTL | clean, clean |
| `test_ports` in the regression below | 8/8 pass |
| the three wrong-port stubs | each fails lint, as it should |
| the parameter stub | clean: the known gap |

The regression: `src/common/util/opendv regress fp16_mul fp16_mul_wide
--master-seed 86` (see the [regression results](sweeps.md#results)).

The sign-off regression, `src/common/util/opendv regress fp16_mul fp16_mul_wide
--seeds 20 --master-seed 74` (#74), passes `test_ports` on all 20 seeds: see
[regression.md](regression.md).
