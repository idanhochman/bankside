# test_ports and the lint check of the ports

Owner: DV. Shows that the [FADD-1] port list is checked: by `test_ports`,
which sees the toplevel's handles, and by `opendv lint fp16_add_wide`, which
fails when `fp16_add` has a port more, a port less, a port of another width
or of another direction.

Covers: [FADD-1], [FADD-9]. Testplan: [`../README.md`](../README.md),
"Harness" and "Directed tests". Not covered: [FADD-1]'s "no parameters"
(lint can't see one, and cocotb shows a parameter and a `localparam` alike;
`test_ports` logs the constant handles it finds for design review: none on
the merged RTL).

All runs on this page are at commit `fca8171`, opendv 0.1.4 (Verilator 5.052).
Commands are from the repo root.

[FADD-1]: ../../doc/README.md#ports
[FADD-9]: ../../doc/README.md#the-result

## How the ports are checked

- **`test_ports`**: `a`, `b` and `s` exist as handles and are 16 bits wide;
  no toplevel handle is named `clk`, `clock`, `rst`, `rst_n`, `reset`, `en`,
  `enable`, `subtract`, `op`, `mode`, `rm`, `round_mode`, `flags`,
  `invalid`, `overflow`, `underflow` or `inexact`; worked case #1 gives
  0x4000. cocotb also sees internal signals and can't tell a port's
  direction, so this is a check of names only.
- **`opendv lint fp16_add_wide`**: the wide wrapper
  ([`../wide/fp16_add_wide.sv`](../wide/fp16_add_wide.sv)) connects each lane
  by name, `.a()`, `.b()` and `.s()` only, and Verilator `-Wall` warns on a
  missing pin, a width mismatch or an undriven output. Clean means zero
  warnings. This is the real check of the port list.

**`sub` is left out of `test_ports`' list**, though the testplan lists it
(#100). The first run of `test_ports` on the merged RTL failed with `handles
['sub'] exist`. The dump's signal list (`waves list` on a `test_worked_cases`
run) shows `fp16_add.sub` as a 1-bit signal among about forty internal ones,
and `opendv lint fp16_add_wide` is clean, so it is not a port: it is the
internal *sub* (the signs differ) that the spec's own informative structure
names ([One way to compute it](../../doc/README.md#one-way-to-compute-it),
step 1). The test was wrong, not the RTL; a `sub` **port** is caught by lint,
below.

## On the merged RTL

```
$ src/common/util/opendv lint fp16_add
fp16_add: clean  (1 file)
$ src/common/util/opendv lint fp16_add_wide
fp16_add_wide: clean  (2 files)
$ src/common/util/opendv run fp16_add:test_ports --seed 3 --no-waves
PASS  test_ports   seed 3   sim time 1 ns
```

with `constant handles (a parameter or a localparam; for design review):
none` in its log.

## The check can fail

Three throwaway opendv targets in `dv/sim/scratch/` (git-ignored, deleted
after), each the real wrapper `fp16_add_wide.sv` around a stub `fp16_add`
(in a file named `fp16_add.sv`, so Verilator's file-name warning doesn't
add noise). `opendv lint <stub>` from `dv/sim/scratch/`:

| Stub | Lint | The warning that names the fault |
|---|---|---|
| `port_sub`: an extra `input logic sub` | 1 warning, exit 1 | `%Warning-PINMISSING: .../wide/fp16_add_wide.sv:14:14: Instance has missing pin: 'sub'` |
| `port_s15`: `s` is `logic [14:0]` | 3 warnings, exit 1 | `%Warning-WIDTHTRUNC: .../wide/fp16_add_wide.sv:17:8: Output port connection 's' expects 15 bits on the pin connection, but pin connection's SEL generates 16 bits.` (the other two: the stub's own unused bits `a[15]`, `b[15]`) |
| `port_dir`: `s` declared `input` | 1 warning, exit 1 | `%Warning-UNDRIVEN: .../wide/fp16_add_wide.sv:11:30: Signal is not driven: 's'` |

So an extra subtract input, a narrower result and an inverted direction each
fail the lint gate; the merged RTL passes it.

## Results

| Run | Result |
|---|---|
| `opendv lint fp16_add`, `opendv lint fp16_add_wide` | clean, clean |
| `test_ports`, seed 3 | pass |
| the three stubs | each fails lint, as it should |
