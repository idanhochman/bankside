# fp16_add: verification review pages

Owner: DV. Each page shows that a test works: waveforms of the RTL under the
test, a run where the check fails on purpose, and a toy example of the test
code if it's complicated. Images go in `img/`. Each page names the commit and
the command that produced it.

| Page | Shows |
|---|---|
| [worked_cases.md](worked_cases.md) | `test_worked_cases`, the two oracles (NumPy and DV's integer model) and the NaN rule; the oracles' self-check; one expected bit flipped caught; a 0x7FFF NaN passing a class match and caught by the real rule |
| [zero_sums.md](zero_sums.md) | `test_zero_sums`: every zero result of the 2³² pairs, the one −0; a design giving −0 for x + (−x) caught |
| [ties.md](ties.md) | the reference model traced on one tie; `test_ties`' four families and their counts; the testplan's counts recomputed by the self-check; ties rounded away from zero caught |
| [double_rounding.md](double_rounding.md) | `test_double_rounding`: D1 to D6 and C7 on the RTL; a 12-bit intermediate failing D1, as the spec predicts |
| [wide_harness.md](wide_harness.md) | the `fp16_add_wide` target, the harness shared with fp16_mul; a wrapper with two lanes crossed caught |
| [sweeps.md](sweeps.md) | `test_sweep` and `test_swapped`: the weighted draws, the stimulus floors, the coverage bins; uniform draws tripping the floors; #87's first 8-seed regression |
| [ports_lint.md](ports_lint.md) | `test_ports` and `opendv lint fp16_add_wide`; three port stubs (an extra `sub` input, a 15-bit `s`, `s` as an input) caught by lint |
| [regression.md](regression.md) | the 20-seed sign-off regression of both targets (#78), the sweep's coverage totals, the rates on the RTL and the sizes chosen; the exhaustive self-check |

The toy scripts (`*_toy.py`, with `toy_path.py`) run with the venv's Python
and no simulator: `.venv/bin/python src/fp16_add/dv/doc/<name>_toy.py`.
