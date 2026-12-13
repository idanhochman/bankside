# ANEMOS: pinned build and a NOP/EXIT kernel

Owner: DV. Task #112, approved in #108: ANEMOS is the second reference model
([VER-2]), used as a pinned external dependency. It is fetched at one commit
into a git-ignored folder and built there, locally; it isn't vendored, isn't
a submodule and doesn't run in CI. This page shows that one command builds it
from a clean checkout and runs a kernel on it, and that the kernel's check can
fail.

All runs on this page are at bankside commit `802846e`, on the machine
described under [Toolchain](#toolchain).

[VER-2]: ../README.md#three-independent-checks

## The command

From the repo root:

```
src/top/dv/anemos/fetch_build.sh --fresh    # clean: delete src/top/dv/anemos/sim/, fetch, build, run
src/top/dv/anemos/fetch_build.sh            # reuse the checkout and build, run
src/top/dv/anemos/fetch_build.sh --no-run   # fetch and build only
```

It takes 16 s from a clean state (clone, compile, run) on the machine below.

| Step | What it does |
|---|---|
| toolchain | checks `git`, `make`, `g++`, `python3`, and that a SystemC program compiles and links with `-std=$CXXSTD`; prints their versions; installs nothing, and stops with what's missing |
| fetch | clones `https://github.com/gem5-X/cnm_framework.git` into `src/top/dv/anemos/sim/cnm_framework/` and checks out the pinned commit, detached; refuses a checkout that isn't at the pin or has local changes (`--fresh` starts over); refuses a tree that mentions PIMSimulator or PIMLibrary |
| build | [anemos.mk](../anemos/anemos.mk) builds ANEMOS's pseudo-channel simulator `pim-cores` from its unchanged sources, and DV's layout probe [layout.cpp](../anemos/layout.cpp), into `src/top/dv/anemos/sim/build/` |
| run | [nop_exit.py](../anemos/nop_exit.py) writes a NOP/EXIT kernel as ANEMOS's command file, runs `pim-cores` on it in `src/top/dv/anemos/sim/run/nop_exit/`, and checks ANEMOS's VCD; exits 1 on a failure |

The layout follows the plan of #111 (`src/top/dv/anemos/`, with the checkout
under `sim/`, which `.gitignore`'s `src/**/sim/` line ignores). Nothing from
ANEMOS is in the repo: `git status` shows nothing under `sim/` after a run.

## The pinned commit

| | |
|---|---|
| Repository | github.com/gem5-X/cnm_framework |
| Commit | `f2d401874d9931e10dbdfdd841d2034f290297c7` (2024-09-30, "Changed framework name"), the head of its `main` when pinned |
| Licence | BSD 3-Clause, "Copyright (c) 2024, gem5-X"; source files "Copyright EPFL 2021" to 2024; `src/half.hpp` and `inputs/src/half.hpp` (the `half` library, MIT, Christian Rau) |
| Same commit as | the spec's ANEMOS facts (`src/top/doc/examples/anemos_ctrl.cpp`, `anemos_fp.cpp`) and #111's plan |

**Samsung material:** the tree at this commit was searched for PIMSimulator,
PIMLibrary, Samsung and Samsung's product names, and its copyright lines were
listed. Nothing is from PIMSimulator or PIMLibrary: every copyright line is
gem5-X's, EPFL's or the `half` library's. The one hit is a comment in two of
ANEMOS's Ramulator configuration files (`ramulator_files/configs/HBM_AB-config.cfg`
and `HBM2_AB-config.cfg`, "16 to match" followed by a Samsung product name),
which names prior art; neither file is built or used here. The script repeats
the PIMSimulator/PIMLibrary search on every fetch, in case the pin moves.

## Toolchain

The toolchain is the user's; the script checks it and installs nothing.

| Needs | Used here | Notes |
|---|---|---|
| SystemC 2.3, headers and library | 2.3.4 (Ubuntu 24.04 `libsystemc-dev` 2.3.4-3build1, built for C++17) | found by the compiler's default paths, or under `$SYSTEMC_HOME` (`include/` and `lib-linux64/`, `lib64/` or `lib/`) |
| g++ with C++17 | 13.3.0 | `CXXSTD` (default `c++17`) must be the standard the SystemC library was built for |
| GNU make | 4.3 | |
| git | 2.43.0 | network access to github.com for the first fetch |
| Python 3 | 3.12.3 | standard library only |
| GTKWave's `vcd2fst` (optional) | GTKWave 3.3.116 (Ubuntu `gtkwave`) | only for this page's image; the check doesn't need it |

Not needed: Ramulator, which ANEMOS's own flow (`inputs/assembly2sc.sh`) uses
to schedule DRAM commands. DV writes the command file directly (below), so
Ramulator isn't fetched or built.

**Why not ANEMOS's own makefile.** `build/makefile` compiles with
`-std=c++11` and `-I/opt/systemc/include`. Run as is against the SystemC
above, every object compiles and the link fails with
`undefined reference to sc_core::sc_api_version_2_3_4_cxx201103L<...>`: SystemC
checks at link time that the program and the library were built for the same
C++ standard, and Ubuntu's library exports only
`sc_api_version_2_3_4_cxx201703L`. ANEMOS's README asks for SystemC "build with
C++11". [anemos.mk](../anemos/anemos.mk) builds the same sources with the same
flags (`-O0 -g3 -Wall -fmessage-length=0`), but `-std=$CXXSTD`; with a SystemC
built for C++11, `CXXSTD=c++11` builds exactly ANEMOS's configuration (not
tried here: no such SystemC on this machine). It compiles the 12 files of
`src/` and the pseudo-channel testbench (`src/tb/pch_main.cpp`,
`pch_driver.cpp`, `pch_monitor.cpp`); ANEMOS's makefile also links the other
units' drivers and monitors, which `pch_main`'s `sc_main` doesn't reach. All
compile without a warning. **[bankside]**

## The kernel and the check

The kernel is two CRF entries, written by the host, then four PIM commands:

| CRF | Word | Source |
|---|---|---|
| 0 | `NOP 1` = 0x00000800 | the [programmer's guide](../../doc/programmers_guide.md#anemoss-layout): the control format is the same in ANEMOS and bankside (OPCODE 31–28, IMM0 18–11); NOP is opcode 0, IMM0 its length |
| 1 | `EXIT` = 0x20000000 | the same; EXIT is opcode 2 |

`nop_exit.py` first checks these two words against ANEMOS's own `opcodes.h`,
as printed by the layout probe; a mismatch would fail the run as a finding
against the guide. They match.

**The command file** is ANEMOS's input to `pim-cores` (`.sci0`: cycle,
address, command, data), one command per cycle. Its address fields come from
ANEMOS's `cnm_base.h` and `defs.h` (default configuration: 32 CRF entries, 8
GRF, SRF_A and SRF_M entries, one core per pseudo-channel), printed by the
layout probe, so no ANEMOS number is copied by hand: row MSB (address bit 32)
= 1 is a register-file write, with the file in the rest of the row (CRF = 0)
and the entry in the column (bits 14–10); row MSB = 0 is a PIM command.

```
1 0x100000000 WR 0x800          CRF[0] <- NOP 1
2 0x100000400 WR 0x20000000     CRF[1] <- EXIT
3 0x0 RD                        PIM command: bank 0, row 0, column 0
4 0x0 RD
5 0x0 RD
6 0x0 RD
```

**The check** reads ANEMOS's VCD at each rising clock edge, with the values
just before the edge (what the clocked logic samples), and requires:

1. two CRF writes, to entries 0 and 1 (`crf_wr_en`, `crf_wr_addr`);
2. at the four PIM commands (`RD` = 1), the decoder sees (`PC`, `instr`) =
   (0, NOP 1), (1, EXIT), (0, NOP 1), (1, EXIT): the kernel ran, EXIT sent the
   PC back to 0, and the next command started it again;
3. no bank write (ANEMOS's results file, one line per bank store, is empty).

## Result: PASS

`src/top/dv/anemos/fetch_build.sh --fresh` at `802846e`, the end of its output:

```
values just before each rising edge of clk (3333 ps), from .../sim/run/nop_exit/pch_wave.vcd:
cycle  time(ps)  RD  WR crf_wr_en crf_wr_addr  PC      instr
    0      3333   0   0         0           0   0 0x00000000
    1      6666   0   1         1           0   0 0x00000000
    2      9999   0   1         1           1   0 0x00000800
    3     13332   1   0         0           0   0 0x00000800
    4     16665   1   0         0           0   1 0x20000000
    5     19998   1   0         0           0   0 0x00000800
    6     23331   1   0         0           0   1 0x20000000
    7     26664   0   0         0           0   0 0x00000800
    8     29997   0   0         0           0   0 0x00000800
    9     33330   0   0         0           0   0 0x00000800

PASS: ANEMOS loaded NOP 1 and EXIT into CRF[0..1] and ran them twice: (0, NOP 1), (1, EXIT), (0, NOP 1), (1, EXIT); no bank writes
```

![ANEMOS runs the NOP/EXIT kernel](img/anemos_nop_exit.png)

*Figure 1: ANEMOS's `pim-cores` on the NOP/EXIT kernel. A, B: the host's CRF
writes take effect (entry 0 = 0x00000800, entry 1 = 0x20000000, on `ext2crf`).
C to F: the four PIM commands (`RD`), each checked at the edge that ends it:
NOP at PC 0, EXIT at PC 1, then NOP at PC 0 again, since EXIT reset the PC.
Source: [anemos_nop_exit.waves.yaml](img/anemos_nop_exit.waves.yaml), at commit
`802846e`: `src/top/dv/anemos/fetch_build.sh --fresh` (needs `vcd2fst` for the
image's FST).*

## The check can fail

Two runs broken on purpose, after the build above (`python3 -I
src/top/dv/anemos/nop_exit.py --break <what>`); both exit 1.

`--break stimulus` writes `NOP 1` into CRF[1] instead of EXIT. ANEMOS runs on
past the end of the kernel, into entries the host never wrote (ANEMOS clears
its CRF on reset, so they read 0, a `NOP 0`):

```
FAIL: (PC, word) at the PIM commands: (0, 0x00000800), (1, 0x00000800), (2, 0x00000000), (3, 0x00000000); expected (0, 0x00000800), (1, 0x20000000), (0, 0x00000800), (1, 0x20000000)
```

`--break expected` leaves the run alone and expects (2, 0x00000000) at the
third command:

```
FAIL: (PC, word) at the PIM commands: (0, 0x00000800), (1, 0x20000000), (0, 0x00000800), (1, 0x20000000); expected (0, 0x00000800), (1, 0x20000000), (2, 0x00000000), (1, 0x20000000)
```

## What the run tells the later tasks

Read from this run, not from the spec, and for DV's harness only:

- `pim-cores` can be driven with a command file DV writes itself: no
  Ramulator, no ANEMOS assembler. A PIM `RD` with row MSB 0 triggers one
  decode; a register-file `WR` with row MSB 1 loads an entry. This is the
  `.sci0` route that #111's plan keeps as #118's fallback; whether one
  `imc_core` can be driven alone from a testbench of DV's is still #118's to
  find out.
- ANEMOS's CRF reads 0 at entries never written after reset, as the system
  testplan's difference table says ("ANEMOS clears them").

## Not verified

- A SystemC outside the default paths (`SYSTEMC_HOME`), and `CXXSTD=c++11`
  with a C++11 SystemC: the code paths exist but only Ubuntu's C++17 library
  was available.
- Other machines and distributions; the script uses `nproc`, `readlink -f`
  and GNU make.

## Requirements

No top-level requirement is checked here: this is the infrastructure [VER-2]
runs on. The tests that use it (#116, #118, #119) map their requirement IDs.
