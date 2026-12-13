# top: verification review pages

Owner: DV. Each page shows that a test works: waveforms of the RTL under the
test, a run where the check fails on purpose, and a toy example of the test
code if it's complicated. Images go in `img/`. Each page names the commit and
the command that produced it.

| Page | Shows |
|---|---|
| [anemos_build.md](anemos_build.md) | ANEMOS fetched at a pinned commit, built and run on a NOP/EXIT kernel by one command (#112); the toolchain; a broken kernel and a wrong expected sequence caught |
