#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the notification spool importer and search helpers."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest

_REPO = Path(__file__).parents[2]
_FUNCTIONS = _REPO / ".config" / "fish" / "functions"
_FISH = shutil.which("fish")
_SQLITE = shutil.which("sqlite3")


def _run(
    tmp_path: Path,
    *arguments: str,
    spool: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``notif`` with an isolated database and spool."""
    assert _FISH is not None
    environment = os.environ | {
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path),
        "NOTIF_SPOOL": str(spool or tmp_path / "notifications.tsv"),
    }
    command = (
        f"source {shlex.quote(str(_FUNCTIONS / 'errlog.fish'))}; "
        f"source {shlex.quote(str(_FUNCTIONS / 'notif.fish'))}; "
        f"notif {shlex.join(arguments)}"
    )
    return subprocess.run(
        [_FISH, "-c", command],
        capture_output=True,
        check=False,
        env=environment,
        text=True,
    )


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_import_and_tail(tmp_path: Path) -> None:
    spool = tmp_path / "notifications.tsv"
    spool.write_text(
        f"{int(time.time())}\tcom.example.app\tPackage arrived\tDelivered\n"
    )

    imported = _run(tmp_path, "import", spool=spool)
    tail = _run(tmp_path, "tail", "5", spool=spool)

    assert imported.returncode == 0
    assert "imported 1 notification" in imported.stdout
    assert "[com.example.app] Package arrived — Delivered" in tail.stdout
    assert not spool.exists()


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_search_matches_title_and_text(tmp_path: Path) -> None:
    now = int(time.time())
    spool = tmp_path / "notifications.tsv"
    spool.write_text(
        f"{now}\tcom.example.app\tPackage arrived\tDelivered\n"
        f"{now + 1}\tcom.example.news\tHeadline\tSomething happened\n"
    )

    _run(tmp_path, "import", spool=spool)
    result = _run(tmp_path, "search", "delivered", spool=spool)

    assert result.returncode == 0
    assert "Package arrived" in result.stdout
    assert "Headline" not in result.stdout


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_stats_counts_recent_notifications(tmp_path: Path) -> None:
    now = int(time.time())
    spool = tmp_path / "notifications.tsv"
    spool.write_text(
        f"{now}\tcom.example.app\tOne\tFirst\n"
        f"{now}\tcom.example.app\tTwo\tSecond\n"
        f"{now}\tcom.example.news\tThree\tThird\n"
    )

    _run(tmp_path, "import", spool=spool)
    result = _run(tmp_path, "stats", spool=spool)

    assert "2\tcom.example.app" in result.stdout
    assert "1\tcom.example.news" in result.stdout


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_malformed_line_is_skipped(tmp_path: Path) -> None:
    spool = tmp_path / "notifications.tsv"
    spool.write_text(f"{int(time.time())}\tcom.example.app\tMissing text\n")

    result = _run(tmp_path, "import", spool=spool)

    assert result.returncode == 0
    assert "no notifications to import" in result.stdout
    assert "Missing text" in (tmp_path / "notifications.tsv.bad").read_text()


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_spool_values_are_bound_parameters_not_sql(tmp_path: Path) -> None:
    now = int(time.time())
    spool = tmp_path / "notifications.tsv"
    payload = "a'b\"; DROP TABLE notifications; --"
    spool.write_text(
        f"{now}\tcom.example.o'brien\tIt's here\t{payload}\n"
    )

    imported = _run(tmp_path, "import", spool=spool)
    tail = _run(tmp_path, "tail", "1", spool=spool)

    assert imported.returncode == 0
    assert payload in tail.stdout
    assert "com.example.o'brien" in tail.stdout


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_a_duplicate_spool_line_is_imported_once(tmp_path: Path) -> None:
    now = int(time.time())
    spool = tmp_path / "notifications.tsv"
    line = f"{now}\tcom.example.app\tSame\tBody\n"
    spool.write_text(line)
    _run(tmp_path, "import", spool=spool)

    spool.write_text(line)
    _run(tmp_path, "import", spool=spool)
    tail = _run(tmp_path, "tail", "5", spool=spool)

    assert tail.stdout.count("Same") == 1


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
def test_an_interrupted_importing_file_is_recovered(tmp_path: Path) -> None:
    spool = tmp_path / "notifications.tsv"
    importing = tmp_path / "notifications.tsv.importing"
    importing.write_text(f"{int(time.time())}\tcom.example.app\tRecovered\tBody\n")

    result = _run(tmp_path, "import", spool=spool)

    assert result.returncode == 0
    assert "imported 1 notification" in result.stdout
    assert not importing.exists()
    assert "Recovered" in _run(tmp_path, "tail", "1", spool=spool).stdout


@pytest.mark.skipif(_FISH is None or _SQLITE is None, reason="fish or sqlite3 missing")
@pytest.mark.parametrize(
    "arguments",
    [("tail", "1; DROP TABLE notifications"), ("stats", "x")],
)
def test_non_integer_limits_are_rejected(
    tmp_path: Path, arguments: tuple[str, str]
) -> None:
    result = _run(tmp_path, *arguments)

    assert result.returncode == 2
    assert "integer" in result.stderr
