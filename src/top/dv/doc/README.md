# top: verification review pages

Owner: DV. Each page shows that a test works: waveforms of the RTL under the
test, a run where the check fails on purpose, and a toy example of the test
code if it's complicated. Images go in `img/`. Each page names the commit and
the command that produced it.

| Page | Shows |
|---|---|
| [anemos_build.md](anemos_build.md) | ANEMOS fetched at a pinned commit, built and run on a NOP/EXIT kernel by one command (#112); the toolchain; a broken kernel and a wrong expected sequence caught |
| [anemos_probes.md](anemos_probes.md) | one probe per row of the ANEMOS differences tables, run on ANEMOS (#116, rerun against the settled spec in #147): what ANEMOS does against what the spec says, the spec gaps filed and settled, probes broken on purpose |
| [asm.md](asm.md) | the assembler and ISA tables (#113): the guide's words taken apart, [TOP-HAZ-3] slot traces, 56 unit tests passing, 16 faults put in on purpose and each caught |
| [anemos_translate.md](anemos_translate.md) | the ANEMOS translator, host streams, exclusions report and runner (#118): a toy kernel through every step and on ANEMOS, the unit tests passing, faults put in on purpose and each caught |
| [model.md](model.md) | the reference model's functional core (#114): a MAD traced cycle by cycle through the harness and the stage functions next to the NumPy oracle, the guide's case 9 slot by slot, 44 unit tests passing against NumPy, 26 faults put in on purpose and each caught; the rule no #114 test could observe (#155) is caught by #115's tests |
| [model_cycle.md](model_cycle.md) | the reference model's cycle level (#115): the theory of operation's cases A and B cycle by cycle next to the spec's tables, EXIT with a loop active (#155's case G), the slot count across a reset, 37 unit tests passing, 17 cycle-level faults put in on purpose and each caught |
| [vs_anemos.md](vs_anemos.md) | VER-2 on directed kernels (#119): the lane masks in the model, a toy kernel through the model, ANEMOS and the lane-by-lane comparison, 45 directed kernels with the masked lanes and the exclusions counted, the SRF NaN cases measured on ANEMOS, faults put in on purpose and each caught |
| [testplan.md](testplan.md) | the machine-readable system testplan (#120): every `[TOP-...]` ID mapped to written or planned tests or an uncovered reason, one ID traced through the check, the coverage counts, 14 faults put in a copy of the yaml and each caught |
