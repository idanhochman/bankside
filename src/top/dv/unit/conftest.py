"""pytest configuration for src/top/dv/unit. Owner: DV.

- puts src/top/dv/env/ and src/common/dv/env/ on sys.path, as opendv's
  `dv.pythonpath` does for the cocotb tests;
- `--seed N` (default: random, printed in the session header); the `rng`
  fixture is a random.Random seeded with the seed and the test's node id,
  so selecting or reordering tests doesn't change any test's values;
- a failing test prints its rerun line, from the repo root.
"""
import os
import random
import shlex
import sys
from pathlib import Path

import pytest

UNIT = Path(__file__).resolve().parent
REPO = UNIT.parents[3]
for p in (UNIT.parent / "env", REPO / "src" / "common" / "dv" / "env"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

_seed = None


def pytest_addoption(parser):
    parser.addoption("--seed", type=int, default=None,
                     help="seed for every test's generator (default: random, printed)")


def pytest_configure(config):
    global _seed
    _seed = config.getoption("--seed")
    if _seed is None:
        _seed = random.SystemRandom().randrange(1 << 31)


def pytest_report_header(config):
    return f"seed: {_seed}   (rerun with --seed {_seed})"


@pytest.fixture
def seed():
    return _seed


@pytest.fixture
def rng(request):
    return random.Random(f"{_seed}:{request.node.nodeid}")


def _rerun(item):
    path = os.path.relpath(item.path, REPO)
    name = item.nodeid.split("::", 1)[1]
    return f".venv/bin/python -m pytest {shlex.quote(path + '::' + name)} --seed {_seed}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.failed:
        rep.sections.append(("rerun", _rerun(item)))
