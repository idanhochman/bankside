# opendv.yaml in bankside

Two kinds of file, both named `opendv.yaml`, both DV's. Paths inside a file are
relative to that file. opendv rejects an unknown key and names the one you
probably meant.

## The root project file

```yaml
version: 1
project: bankside
targets:                     # every module, listed as soon as it exists
  - src/fp16_mul
  - src/fp16_add
defaults:
  seeds: 8                   # random seeds per test in a regression
  timeout: 1h                # a run still going after this is stopped (an error); none = no limit
  waves: false               # FST dumps in regress only; run always dumps
  code_cov: false
  sim:
    build_args: [--x-initial, unique]       # random-capable initial values
    plusargs: [+verilator+rand+reset+2]     # randomise them from the seed ([TOP-ARCH-9])
```

## A module's target file

```yaml
version: 1
name: fp16_mul               # the target's name on the command line
toplevel: fp16_mul           # the RTL module at the top
rtl:
  filelist: rtl/fp16_mul.f   # the designer's; nested lists with -F
  parameters: {}             # toplevel parameters, passed as -G
dv:
  tests: [test_*]            # cocotb modules in dv/tests/ (globs allowed)
  pythonpath: [../common/dv] # shared DV code from other folders
coverage:
  functional: coverage.yml   # the file tests write with cocotb-coverage
seeds: 20                    # this target's seeds, instead of the default
timeout: 10m                 # this target's run limit, instead of the default
waves: true                  # this target's waves, instead of the default
sim:
  build_args: []             # added after the project's
  plusargs: []               # added after the project's
```

Only `toplevel` and `rtl.filelist` are required.

## A test's own settings

An entry of `dv.tests` is a module name or glob, or a test function with
settings under it:

```yaml
dv:
  tests:
    - test_*                        # every other test, with the target's settings
    - test_random_ops:
        seeds: 50                   # a count or a list
        plusargs: [+N=5000, +MIX=subnormal]   # after the project's and the target's
        timeout: 30m
    - test_traffic:                 # one function, two entries: each needs a name
        name: traffic_burst
        plusargs: [+MODE=burst]
    - test_traffic:
        name: traffic_random
        plusargs: [+MODE=random]
    - test_long:
        skip: true                  # not in a regression unless named; run works
        waves: true                 # dump this test's waves in a regression
```

- A test listed with settings runs only as its entries; the `test_*` glob
  doesn't add another run of it.
- `regress fp16_mul:test_traffic` runs both entries. `run` takes an entry's
  name: `run fp16_mul:traffic_burst --seed 5`. Repro lines name the entry.
- The test reads them with `cocotb.plusargs`:
  `n = int(cocotb.plusargs.get("N", 1000))`; a bare `+FLAG` is
  `"FLAG" in cocotb.plusargs`. Give every plusarg a default, so the test also
  runs without it.
- opendv refuses a function listed twice without names, two entries with one
  name, and an entry whose function doesn't exist (a typo or a rename).
- `build_args` can't be per test: a target's tests share one build. `dv/env/` goes on the
Python path by itself when it exists.

## Suites: the CI sanity set

`dv.suites` names sets of a target's tests. Every module with tests has a
`sanity` suite, which CI runs on every PR:

```yaml
dv:
  tests: [test_*]
  suites:
    sanity: [test_ports, test_worked_cases]   # test or entry names, or globs
```

```
src/common/util/opendv regress --all --suite sanity --seed-list 1
```

- Pick tests that are short and touch the main paths: a port check and a
  handful of directed cases, not sweeps. Keep a module's sanity set under
  about 30 s of runs at one seed. All of bankside's sanity sets together,
  compiling included, must fit in CI's 5 to 10 minutes at the end of the
  project.
- One fixed seed (`--seed-list 1`), so a CI failure always replays.
- An entry that matches no test is an error, so rename the suite's entry
  when you rename a test. A `skip: true` test is in only if named exactly.
- `opendv tests <target>` shows each test's suites;
  `opendv tests --all --suite sanity` lists CI's whole set.
- A target with no `sanity` suite is skipped with a note under `--all`;
  naming it (`regress fp16_mul --suite sanity`) is an error.

## Precedence

- `seeds`, `waves` and `timeout`: the command line (seeds and waves only),
  then the test's entry, then the target, then `defaults`. The built-in
  timeout is 1 hour.
- `waves`, wherever it's set, is for `regress` only. `run` always dumps
  `dump.fst` unless you pass `--no-waves`, so `waves: false` on an entry
  doesn't stop `run` from dumping.
- `sim.build_args`: the project's, then the target's, both used.
- `plusargs`: the project's, then the target's, then the test's, all used.
- Seeds start at 1: Verilator reads seed 0 as "pick one at random", so opendv
  refuses it.
