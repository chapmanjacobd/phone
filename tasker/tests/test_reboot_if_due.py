#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the every-3-days reboot helper."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parents[1] / "reboot_if_due.py"
_LOADER = importlib.machinery.SourceFileLoader("reboot_if_due", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("reboot_if_due", _LOADER)
assert _SPEC is not None
rid = importlib.util.module_from_spec(_SPEC)
sys.modules["reboot_if_due"] = rid
_LOADER.exec_module(rid)


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(rid)
    assert failures == 0


@pytest.mark.parametrize(
    ("uptime_days", "expected"),
    [
        (0, False),
        (2, False),
        (3, True),
        (4, True),
    ],
)
def test_reboot_is_due_on_the_third_day_after_boot(
    uptime_days: int, expected: bool
) -> None:
    now = datetime(2026, 1, 4, 5, 0)

    assert rid.is_due(now, uptime_days * 86400, days=3) is expected


def test_reboot_is_due_exactly_at_the_boundary() -> None:
    now = datetime(2026, 1, 4, 5, 0)

    assert rid.is_due(now, 3 * 86400, days=3)


def test_boot_date_uses_the_calendar_not_a_fractional_uptime() -> None:
    now = datetime(2026, 1, 4, 5, 0)

    assert rid.boot_date(now, 3 * 86400 - 1) == datetime(2026, 1, 1, 5, 0).date()


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0m"),
        (59, "0m"),
        (60, "1m"),
        (3599, "59m"),
        (3600, "1h 0m"),
        (90061, "1d 1h"),
        (259200, "3d 0h"),
    ],
)
def test_format_uptime(seconds: int, expected: str) -> None:
    assert rid.format_uptime(seconds) == expected


def test_read_uptime_reads_the_first_field(tmp_path: Path) -> None:
    uptime = tmp_path / "uptime"
    uptime.write_text("259200.42 1000000.00\n", encoding="utf-8")

    assert rid.read_uptime(uptime) == 259200.42


def test_reboot_uses_rish(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(
        command: list[str], **kwargs: object
    ) -> rid.subprocess.CompletedProcess[str]:
        calls.append(command)
        return rid.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(
        rid, "find_rish", lambda: "/data/data/com.termux/files/usr/bin/rish"
    )
    monkeypatch.setattr(rid.subprocess, "run", fake_run)

    ok, message = rid.reboot()

    assert ok
    assert message == ""
    assert calls == [["/data/data/com.termux/files/usr/bin/rish", "-c", "reboot"]]


def test_shizuku_is_available_only_when_rish_can_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rid, "find_rish", lambda: "/data/data/com.termux/files/usr/bin/rish"
    )
    results = iter((0, 1))

    def fake_run(
        command: list[str], **kwargs: object
    ) -> rid.subprocess.CompletedProcess[str]:
        return rid.subprocess.CompletedProcess(command, next(results), "", "")

    monkeypatch.setattr(rid.subprocess, "run", fake_run)

    assert rid.shizuku_available()
    assert not rid.shizuku_available()


def test_shizuku_is_unavailable_without_rish(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rid, "find_rish", lambda: None)

    assert not rid.shizuku_available()


def test_reboot_accepts_an_explicit_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(
        command: list[str], **kwargs: object
    ) -> rid.subprocess.CompletedProcess[str]:
        calls.append(command)
        return rid.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(rid.subprocess, "run", fake_run)

    ok, _ = rid.reboot(shell="su -c")

    assert ok
    assert calls == [["su", "-c", "reboot"]]


def test_reboot_reports_missing_rish(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rid, "find_rish", lambda: None)

    ok, message = rid.reboot()

    assert not ok
    assert "rish" in message
    assert "Shizuku" in message


def test_check_does_nothing_before_the_third_day(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        rid, "reboot", lambda **kwargs: calls.append(kwargs) or (True, "")
    )

    assert rid.main(["check", "--uptime", str(2 * 86400)]) == 0

    assert calls == []
    assert capsys.readouterr().out.startswith("ok|")


def test_check_reboots_on_the_third_day(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(rid, "shizuku_available", lambda: True)
    monkeypatch.setattr(
        rid, "reboot", lambda **kwargs: calls.append(kwargs) or (True, "")
    )

    assert rid.main(["check", "--uptime", str(3 * 86400)]) == 0

    assert calls == [{"shell": None, "timeout": 30.0}]
    assert capsys.readouterr().out.startswith("reboot|")


def test_check_asks_the_user_to_reboot_when_shizuku_is_stopped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(rid, "shizuku_available", lambda: False)
    monkeypatch.setattr(
        rid, "reboot", lambda **kwargs: calls.append(kwargs) or (True, "")
    )

    assert rid.main(["check", "--uptime", str(3 * 86400)]) == 2

    assert calls == []
    assert capsys.readouterr().out.startswith("needs-user|")


def test_check_dry_run_never_reboots(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        rid, "reboot", lambda **kwargs: calls.append(kwargs) or (True, "")
    )

    assert rid.main(["check", "--uptime", str(3 * 86400), "--dry-run"]) == 0

    assert calls == []
    assert capsys.readouterr().out.startswith("would-reboot|")


def test_check_reports_a_failed_reboot(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(rid, "shizuku_available", lambda: True)
    monkeypatch.setattr(rid, "reboot", lambda **kwargs: (False, "rish is not running"))

    assert rid.main(["check", "--uptime", str(3 * 86400)]) == 1

    assert capsys.readouterr().out == "error|reboot|rish is not running\n"


def test_days_must_be_positive() -> None:
    with pytest.raises(SystemExit):
        rid.main(["check", "--uptime", "0", "--days", "0"])
