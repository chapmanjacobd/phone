#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the structured error log helper."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).parents[2]
_FUNCTION = _REPO / ".config" / "fish" / "functions" / "errlog.fish"
_FISH = shutil.which("fish")


def _run(
    tmp_path: Path,
    *arguments: str,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``errlog`` with an isolated state directory."""
    assert _FISH is not None
    environment = os.environ | {
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path),
    }
    command = f"source {shlex.quote(str(_FUNCTION))}; errlog {shlex.join(arguments)}"
    return subprocess.run(
        [_FISH, "-c", command],
        capture_output=True,
        check=False,
        env=environment,
        input=input_text,
        text=True,
    )


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_add_writes_json_line(tmp_path: Path) -> None:
    result = _run(tmp_path, "add", "tasker", "something failed")

    assert result.returncode == 0
    lines = (tmp_path / "tasker" / "errors.jsonl").read_text().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert set(entry) == {"ts", "source", "message"}
    assert entry["source"] == "tasker"
    assert entry["message"] == "something failed"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_add_reads_message_from_stdin(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        "add",
        "--stdin",
        "bt.volume",
        input_text="line one\nline two\n",
    )

    assert result.returncode == 0
    entry = json.loads((tmp_path / "tasker" / "errors.jsonl").read_text())
    assert entry["source"] == "bt.volume"
    assert entry["message"] == "line one line two"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_tail_and_search_format_entries(tmp_path: Path) -> None:
    _run(tmp_path, "add", "tasker", "first failure")
    _run(tmp_path, "add", "fish", "second failure")

    tail = _run(tmp_path, "tail", "1")
    search = _run(tmp_path, "search", "first")

    assert "second failure" in tail.stdout
    assert "first failure" not in tail.stdout
    assert "[tasker] first failure" in search.stdout


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_stats_and_clear(tmp_path: Path) -> None:
    _run(tmp_path, "add", "tasker", "one")
    _run(tmp_path, "add", "tasker", "two")
    _run(tmp_path, "add", "fish", "three")

    stats = _run(tmp_path, "stats")
    assert "2 tasker" in stats.stdout
    assert "1 fish" in stats.stdout

    assert _run(tmp_path, "clear").returncode == 0
    assert (tmp_path / "tasker" / "errors.jsonl").read_text() == ""


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_invalid_search_pattern_is_reported(tmp_path: Path) -> None:
    _run(tmp_path, "add", "tasker", "one")

    result = _run(tmp_path, "search", "[")

    assert result.returncode == 2
    assert "invalid search pattern" in result.stderr


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_long_messages_are_truncated(tmp_path: Path) -> None:
    result = _run(tmp_path, "add", "tasker", "x" * 5000)

    assert result.returncode == 0
    entry = json.loads((tmp_path / "tasker" / "errors.jsonl").read_text())
    assert len(entry["message"]) == 4096


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_non_integer_tail_count_is_rejected(tmp_path: Path) -> None:
    _run(tmp_path, "add", "tasker", "one")

    result = _run(tmp_path, "tail", "1; rm -rf /")

    assert result.returncode == 2
    assert "integer" in result.stderr
