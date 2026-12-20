#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Run the existing git-x* specification suites under pytest."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent

SUITES = (
    "git-xls.test.sh",
    "git-xwhere.test.sh",
    "git-xnames.test.sh",
    "git-xdiff.test.sh",
    "git-xcherry.test.sh",
)


@pytest.mark.parametrize("suite", SUITES)
def test_git_x_suite(suite: str) -> None:
    """The migrated git-x* commands satisfy their existing shell tests."""
    result = subprocess.run(
        ["sh", suite],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
