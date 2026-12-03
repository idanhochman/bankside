# common: testplan

Owner: DV. Readers: everyone, except the designer while writing RTL.

Every requirement ID in `../doc/` appears here, with the tests that check it.
A requirement with no test is listed as uncovered, never left out.

| Requirement | Test(s) | Status |
|---|---|---|

- `env/`: DV code shared by several modules, put on each target's
  `dv.pythonpath` (it is not a test environment of `common` itself):
  - `fp16_bits.py`: binary16 bit patterns, operand classes and the NaN rule
    (a NaN result is expected as exactly 0x7E00), for `fp16_mul` and
    `fp16_add`;
  - `clockless.py`: the cocotb driver of a clockless fp16 unit, one lane or a
    1024-lane wrapper, and the run's seed, generator and rerun line;
  - `lanes.py`: how a wide wrapper's lanes are packed into one integer;
  - `spec_md.py`: reads a table out of a spec's Markdown text.
- `tests/`: the cocotb tests.
- `doc/`: review pages.
