#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for the third-party app wake-lock policy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _support import load_script

aw = load_script("app_wake_locks", "app_wake_locks.py")

_TASKER_DIR = Path(__file__).parents[1]


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(aw)
    assert failures == 0


def test_parse_packages_keeps_only_package_lines() -> None:
    text = (
        "package:com.example.braze\n"
        "WARNING: something else\n"
        "package:com.android.deskclock\r\n"
        "package:not a package\n"
    )

    assert aw.parse_packages(text) == {"com.example.braze", "com.android.deskclock"}


def test_load_allowlist_ignores_comments_and_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "allowlist.txt"
    path.write_text(
        "# alarms\n"
        "com.android.deskclock\n"
        "\n"
        "  com.google.android.calendar  # reminders\n",
        encoding="utf-8",
    )

    assert aw.load_allowlist(path) == {
        "com.android.deskclock",
        "com.google.android.calendar",
    }


def test_load_allowlist_rejects_an_invalid_package(tmp_path: Path) -> None:
    path = tmp_path / "allowlist.txt"
    path.write_text("com.example;id\n", encoding="utf-8")

    with pytest.raises(ValueError, match="not a package name"):
        aw.load_allowlist(path)


@pytest.mark.parametrize(
    ("package", "allowlisted", "mode", "expected_patch", "expected_restore"),
    [
        ("com.example.offender", False, "default", True, False),
        ("com.example.offender", False, "allow", True, False),
        ("com.example.offender", False, "foreground", True, False),
        ("com.example.offender", False, "ignore", False, False),
        ("com.example.offender", False, "deny", False, False),
        ("com.android.deskclock", True, "foreground", False, True),
        ("com.android.deskclock", True, "default", False, False),
        ("com.android.deskclock", True, "ignore", False, True),
        ("com.android.deskclock", True, "deny", False, False),
    ],
)
def test_plan_only_changes_third_party_apps(
    package: str,
    allowlisted: bool,
    mode: str,
    expected_patch: bool,
    expected_restore: bool,
) -> None:
    modes = aw.Modes(
        foreground=frozenset({package}) if mode == "foreground" else frozenset(),
        ignore=frozenset({package}) if mode == "ignore" else frozenset(),
        deny=frozenset({package}) if mode == "deny" else frozenset(),
    )
    allowlist = frozenset({package}) if allowlisted else frozenset()

    changes = aw.plan({package}, allowlist, modes)

    assert (package in changes.patch) is expected_patch
    assert (package in changes.restore) is expected_restore


def _write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _fake_android(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Install fake ``pm`` and ``cmd`` commands that record appops changes."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    changes = tmp_path / "changes.txt"
    _write_executable(
        bin_dir / "pm",
        """#!/bin/sh
if [ "$1" = list ]; then
    printf '%s\\n' \\
        package:com.example.braze \\
        package:com.android.deskclock \\
        package:com.meetup \\
        package:com.example.keep
fi
""",
    )
    _write_executable(
        bin_dir / "cmd",
        """#!/bin/sh
if [ "$1" = appops ] && [ "$2" = query-op ]; then
    case "$4" in
        foreground) printf '%s\\n' com.android.deskclock ;;
        ignore) printf '%s\\n' com.meetup ;;
        deny) printf '%s\\n' com.example.keep ;;
    esac
    exit 0
fi
if [ "$1" = appops ] && [ "$2" = set ]; then
    printf '%s %s %s\\n' "$3" "$4" "$5" >> "$CHANGES"
    exit 0
fi
exit 1
""",
    )
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("CHANGES", str(changes))
    return changes


def test_apply_sets_ignore_and_restores_allowlisted_apps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changes = _fake_android(tmp_path, monkeypatch)
    allowlist = tmp_path / "allowlist.txt"
    allowlist.write_text("com.android.deskclock\n", encoding="utf-8")
    log = tmp_path / "log.jsonl"

    result = aw.apply(
        shell="sh -c", allowlist_path=allowlist, log_path=log, dry_run=False
    )

    assert result == 0
    assert changes.read_text(encoding="utf-8").splitlines() == [
        "com.example.braze WAKE_LOCK ignore",
        "com.android.deskclock WAKE_LOCK default",
    ]
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["patch"] == ["com.example.braze"]
    assert record["restore"] == ["com.android.deskclock"]


def test_apply_dry_run_does_not_change_appops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    changes = _fake_android(tmp_path, monkeypatch)
    allowlist = tmp_path / "allowlist.txt"
    allowlist.write_text("com.android.deskclock\n", encoding="utf-8")
    log = tmp_path / "log.jsonl"

    result = aw.apply(
        shell="sh -c", allowlist_path=allowlist, log_path=log, dry_run=True
    )

    assert result == 0
    assert not changes.exists()
    assert "would_patch=1" in capsys.readouterr().out
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["dry_run"] is True


def test_tracked_allowlist_covers_alarms_and_automation() -> None:
    allowlist = aw.load_allowlist(_TASKER_DIR / "app-wake-lock-allowlist.txt")

    assert {
        "com.android.deskclock",
        "com.app_by_LZ.calendar_alarm_clock",
        "com.google.android.calendar",
        "com.termux",
        "net.dinglisch.android.taskerm",
        "com.tailscale.ipn",
    } <= allowlist


def _write_log(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )


def test_last_success_ignores_dry_runs_and_failed_passes(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    _write_log(
        log,
        [
            {"at": 100.0, "dry_run": False, "errors": []},
            {"at": 200.0, "dry_run": True, "errors": []},
            {"at": 300.0, "dry_run": False, "errors": ["error|patched|com.foo"]},
            {"at": 400.0, "dry_run": False, "errors": []},
            {"at": 500.0, "dry_run": False, "errors": []},
        ],
    )

    assert aw.last_success(log) == 500.0


def test_last_success_ignores_unreadable_lines(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    log.write_text(
        "not json\n"
        '{"at": 123.0, "dry_run": false, "errors": []}\n'
        '["not", "an", "object"]\n',
        encoding="utf-8",
    )

    assert aw.last_success(log) == 123.0


def test_apply_if_due_skips_after_todays_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.jsonl"
    from datetime import datetime

    now = datetime(2026, 12, 3, 23, 5).timestamp()
    _write_log(
        log,
        [
            {
                "at": datetime(2026, 12, 3, 23, 1).timestamp(),
                "dry_run": False,
                "errors": [],
            }
        ],
    )
    monkeypatch.setattr(aw.time, "time", lambda: now)
    calls: list[bool] = []
    monkeypatch.setattr(aw, "apply", lambda **_kwargs: calls.append(True) or 0)

    result = aw.apply_if_due(
        shell=None,
        allowlist_path=tmp_path / "allowlist.txt",
        log_path=log,
        hour=23,
    )

    assert result == 0
    assert calls == []


def test_apply_if_due_runs_after_yesterdays_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.jsonl"
    from datetime import datetime

    now = datetime(2026, 12, 3, 23, 5).timestamp()
    _write_log(
        log,
        [
            {
                "at": datetime(2026, 12, 2, 23, 1).timestamp(),
                "dry_run": False,
                "errors": [],
            }
        ],
    )
    monkeypatch.setattr(aw.time, "time", lambda: now)
    calls: list[bool] = []
    monkeypatch.setattr(aw, "apply", lambda **_kwargs: calls.append(True) or 0)

    result = aw.apply_if_due(
        shell=None,
        allowlist_path=tmp_path / "allowlist.txt",
        log_path=log,
        hour=23,
    )

    assert result == 0
    assert calls == [True]
