# fp16_mul: verification review pages

Owner: DV. Each page shows that a test works: waveforms of the RTL under the
test, a run where the check fails on purpose, and a toy example of the test
code if it's complicated. Images go in `img/`. Each page names the commit and
the command that produced it.

| Page | Shows |
|---|---|
| [worked_cases.md](worked_cases.md) | `test_worked_cases` on the RTL; the oracle's self-check with no RTL; a flipped expected bit and a 0x7E01 NaN both caught, and why a NaN-class match isn't enough |
| [wide_harness.md](wide_harness.md) | the `fp16_mul_wide` target and its five structured-set tests; a toy trace of the lane packing and per-lane check; a wrapper with two lanes swapped caught |
| [sweeps.md](sweeps.md) | `test_sweep` and `test_swapped`; the stimulus self-check tripped by a uniform sweep; #86's first 8-seed regression |
| [ports_lint.md](ports_lint.md) | [FMUL-1] by `opendv lint fp16_mul_wide` and `test_ports`; stubs with an extra, narrower or reversed port caught; a parameter not caught |
| [directed_sets.md](directed_sets.md) | `test_class_matrix`, `test_ties` and `test_no_state` on the RTL; a wrong expected class, a ties-away stub and a latch stub caught, each by the test's check that doesn't use NumPy; lint and latches |
| [regression.md](regression.md) | the 20-seed sign-off regression of both targets (#74), the sweep's coverage totals, the rates on the RTL and the sizes chosen |

[FMUL-1]: ../../doc/README.md#ports
