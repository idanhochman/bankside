# fp16_add: synthesis

Owner: designer. `ppa.yaml` is the last full synthesis run (ORFS on ASAP7,
written by the synth skill's tool), and this file says what its numbers mean
and what they compare against. A `constraint.sdc` or `orfs.mk` here overrides
the common ones, only when this module needs it (say why below). Full run
output is not committed.

## What was run

```
.claude/skills/synth/scripts/synth fp16_add
```

- **Commit:** `935f7e5` (`clean: true`). The RTL (`rtl/fp16_add.sv`,
  `rtl/fp16_add.f`) is unchanged since `aa5ffd3`, the commit of #75.
- **Flow:** ORFS `26Q4-615-g8ba54e723`, ASAP7, the full flow (synthesis,
  floorplan, placement, CTS, routing, finish), 411 s.
- **Settings:** the common `constraint.sdc` and `orfs.mk` (40% utilisation,
  0.60 placement density). fp16_add has no `syn/constraint.sdc` or
  `syn/orfs.mk` of its own; it needs none.
- **Clock:** 3333 ps ([TOP-ARCH-3], 300 MHz). fp16_add has no `clk`
  ([FADD-1], [FADD-3]), so it is timed against a virtual clock with no input
  or output allowance, and the number that matters is its delay.

## Results

| Measure | Value |
|---|---|
| Area, placed and routed (`cells`) | 114.0 µm² |
| Area after synthesis | 110.7 µm² |
| Die (40% utilisation) | 347.3 µm² |
| Cells | 1170 (1057 after synthesis, 50 timing buffers, 0 flops) |
| Delay, `a`/`b` → `s` | 1432.8 ps |
| Slack against 3333 ps | 1900.2 ps |
| DRC violations | 0 |
| Max slew / cap / fanout violations | 0 / 0 / 0 |
| Power | 0.087 mW, OpenSTA's default activity (10% toggle): an indication, not a measurement |

ORFS's two equivalence checks (after repair, `4_rsz_lec_check`, and on the
final netlist, `6_final_lec_check`) both report the circuits identical.

**The worst path** runs from `b[11]` to `s[3]`, through 53 cells. Read from
the cell types in `6_finish.rpt` (not traced net by net to RTL names), it is
the whole datapath in series, as the structure on the review page predicts
([`rtl/doc/fp16_add.md`](../rtl/doc/fp16_add.md#structure)): an exponent bit,
the 5-input OR that tells a subnormal (`eb != 0`, so `feb` and the hidden
bit), the exponent subtractor (`d`), the shift amount `dsh` and the alignment
shift, the 15-bit add or subtract, the leading-zero count and normalising
shift, the rounding increment, and the final result multiplexer into `s[3]`.

One gate on it stands out: a half-adder output (`HAxp5`, `SN`) near the start
drives 15 loads, with a 224 ps slew and 133 ps of delay. It is inside ASAP7's
slew limit (0 violations), and the resizer leaves it alone because the path
has 1900 ps of slack. Under a tighter clock it would be buffered; at 3333 ps
it is part of why the delay describes a relaxed circuit.

**Against the quick run** of #75 (synthesis only, no wires, 1176.5 ps and
110.7 µm²): that run was on the uncommitted working copy (`clean: false`)
later committed unchanged as `aa5ffd3`, so it is an estimate. Placement and
routing add 256 ps (22%) of wire and buffer delay and 3.3 µm² of buffers.

For scale, fp16_mul's full flow at the same settings is 149.2 µm² and
1238.8 ps: the adder is smaller but 194 ps slower.

## Against [FADD-11]

[FADD-11] sets no delay figure: the unit gets one 3333 ps period less the
other parts of [DP-17]'s accumulator loop,

*t*(`fp16_add`) ≤ *T*clk − *t*clk→Q(S4/S5) − *t*(write-port select) −
*t*(write-through multiplexer) − *t*(choice of *r*) − *t*setup(S4/S5)

fp16_add takes at most 1432.8 ps, 43% of the period. That is the worst path
of all, so it bounds both `a` → `s` and `b` → `s`, as [FADD-11] asks. That leaves 1900 ps for one register's clock-to-output and setup
and three multiplexer levels (`top`'s write-port select, `grf_b`'s
write-through on port 2, the choice of *r*). None of those is measured yet;
they are a register and a few gates each, plus the wires that spread them
over 16 lanes. The budget does not plainly fail, so there is no finding.
The whole loop is measured when `pcu_datapath` and `top` are synthesized.

The 3333 ps target is relaxed, so the tools did not push for speed: the
delay describes a relaxed circuit, not the fastest this RTL could go.

[TOP-ARCH-3]: ../../top/doc/theory_of_operation.md#architecture
[FADD-1]: ../doc/README.md#ports
[FADD-3]: ../doc/README.md#behaviour
[FADD-11]: ../doc/README.md#timing
[DP-17]: ../../pcu_datapath/doc/README.md#timing
