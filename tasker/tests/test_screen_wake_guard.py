#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the screen wake guard."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parents[1] / "screen_wake_guard.py"
_LOADER = importlib.machinery.SourceFileLoader("screen_wake_guard", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("screen_wake_guard", _LOADER)
assert _SPEC is not None
swg = importlib.util.module_from_spec(_SPEC)
sys.modules["screen_wake_guard"] = swg
_LOADER.exec_module(swg)


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(swg)
    assert failures == 0


def test_shell_prefixes_prefer_the_local_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(swg.shutil, "which", lambda name: "/usr/bin/rish")

    assert swg.shell_prefixes(None) == [["sh", "-c"], ["/usr/bin/rish", "-c"]]


def test_collection_script_uses_the_android_logcat() -> None:
    script = swg.collection_script(120)

    assert "/system/bin/logcat" in script
    assert "READ_LOGS" in script
    assert "WakeUpreason" in script
    assert "-s PowerManagerService:V" not in script
    assert "##LOGCAT_ERROR" in script
    assert '2>"$err"' in script
    assert 'grep -qiE' in script and '"$err"' in script


def test_collection_script_passes_logcat_a_time_string() -> None:
    script = swg.collection_script(120)

    assert "date -d @$(( $(date +%s) - 120 ))" in script
    assert '-T "$since"' in script


def test_collect_accepts_an_empty_successful_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_run(
        script: str, prefix: list[str], *, timeout: float = 15.0
    ) -> swg.subprocess.CompletedProcess[str]:
        calls.append(prefix)
        return swg.subprocess.CompletedProcess([*prefix, script], 0, "", "")

    monkeypatch.setattr(swg, "run_script", fake_run)

    assert swg.collect("script", shell="sh -c") == ("", "")
    assert calls == [["sh", "-c"]]


def test_collect_keeps_logcat_written_to_stderr() -> None:
    output, diagnostic = swg.collect(
        "echo '##WAKE'; echo 'reason=WAKE_REASON_POWER_BUTTON' >&2",
        shell="sh -c",
        marker="##WAKE",
    )

    assert "WAKE_REASON_POWER_BUTTON" in output
    assert diagnostic == ""


def test_collect_rejects_a_script_that_reports_a_read_error() -> None:
    output, diagnostic = swg.collect(
        "echo '##WAKE'; echo '##LOGCAT_ERROR permission denied' >&2",
        shell="sh -c",
        marker="##WAKE",
        error_marker="##LOGCAT_ERROR",
    )

    assert output == ""
    assert "permission denied" in diagnostic


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            (
                "I PowerManagerService: Waking up from Dozing (uid=1000, "
                "reason=WAKE_REASON_POWER_BUTTON, details=android.policy:POWER)..."
            ),
            swg.Wake("WAKE_REASON_POWER_BUTTON", "android.policy:POWER"),
        ),
        (
            (
                "I PowerManagerService: Waking up from Dozing (uid=1000, "
                "reason=WAKE_REASON_PLUGGED_IN, "
                "details=android.server.power:PLUGGED:true)..."
            ),
            swg.Wake(
                "WAKE_REASON_PLUGGED_IN",
                "android.server.power:PLUGGED:true",
            ),
        ),
        (
            (
                "D MiuiScreenOnProximityLock: WakeUpdetail = "
                "android.server.power:PLUGGED:true,WakeUpreason = "
                "WAKE_REASON_PLUGGED_IN"
            ),
            swg.Wake(
                "WAKE_REASON_PLUGGED_IN",
                "android.server.power:PLUGGED:true",
            ),
        ),
        ("no wake here", None),
    ],
)
def test_parse_wake(text: str, expected: swg.Wake | None) -> None:
    assert swg.parse_wake(text) == expected


def test_parse_wake_uses_the_newest_line() -> None:
    text = """\
Waking up from Dozing (reason=WAKE_REASON_POWER_BUTTON, details=POWER)
Waking up from Dozing (reason=WAKE_REASON_PLUGGED_IN, details=PLUGGED:true)
"""
    assert swg.parse_wake(text) == swg.Wake(
        "WAKE_REASON_PLUGGED_IN", "PLUGGED:true"
    )


@pytest.mark.parametrize(
    ("wake", "config", "expected"),
    [
        (
            swg.Wake("WAKE_REASON_POWER_BUTTON", "android.policy:POWER"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_TAP", "android.policy:GESTURE"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_LIFT", "android.policy:LIFT"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_CAMERA_LAUNCH", "android.policy:CAMERA"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_BIOMETRIC", "android.server.biometrics"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake(
                "WAKE_REASON_UNKNOWN",
                "android.policy:FINGERPRINT:finishCallBack:app",
            ),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake(
                "WAKE_REASON_UNKNOWN",
                "android.policy:FINGERPRINT:UnlockFinishT",
            ),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_WAKE_KEY", "android.policy:KEY"),
            swg.GuardConfig(),
            "user",
        ),
        (
            swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_GESTURE", "android.policy:GESTURE"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_TILT", "android.policy:TILT"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_LID", "android.policy:LID"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_UNFOLD_DEVICE", "android.policy:UNFOLD"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_WAKE_MOTION", "android.policy:MOTION"),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_APPLICATION", "PowerManagerShellCommand"),
            swg.GuardConfig(),
            "application",
        ),
        (
            swg.Wake(
                "WAKE_REASON_APPLICATION",
                "com.android.systemui:full_screen_intent",
            ),
            swg.GuardConfig(),
            "alarm",
        ),
        (
            swg.Wake("WAKE_REASON_SOMETHING_NEW", ""),
            swg.GuardConfig(),
            "machine",
        ),
        (
            swg.Wake("WAKE_REASON_SOMETHING_NEW", ""),
            swg.GuardConfig(block_unknown=False),
            "unknown",
        ),
        (
            swg.Wake("WAKE_REASON_HARDWARE_KEYBOARD", ""),
            swg.GuardConfig(
                allow_reasons=frozenset({"WAKE_REASON_HARDWARE_KEYBOARD"})
            ),
            "user",
        ),
        (None, swg.GuardConfig(), "unreadable"),
    ],
)
def test_classify(
    wake: swg.Wake | None,
    config: swg.GuardConfig,
    expected: str,
) -> None:
    assert swg.classify(wake, config) == expected


def _state(tmp_path: Path) -> tuple[dict[str, object], Path]:
    state = swg.new_state()
    log = tmp_path / "wake-reasons.jsonl"
    return state, log


def _decide(
    state: dict[str, object],
    log: Path,
    wake: swg.Wake | None,
    *,
    now: float = 1_000.0,
    dry_run: bool = False,
    report: bool = False,
    notice_cooldown: float = 3_600,
):
    calls: list[str] = []

    def sleeper() -> tuple[bool, str]:
        calls.append("sleep")
        return True, ""

    events = swg.decide(
        state,
        wake,
        now=now,
        dry_run=dry_run,
        report=report,
        notice_cooldown=notice_cooldown,
        sleeper=sleeper,
        log_path=log,
    )
    return events, calls


def test_plugged_in_wake_is_slept_and_logged(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake(
        "WAKE_REASON_PLUGGED_IN", "android.server.power:PLUGGED:true"
    )

    events, calls = _decide(state, log, wake)

    assert events == [
        "blocked|PLUGGED_IN|android.server.power:PLUGGED:true|screen off"
    ]
    assert calls == ["sleep"]
    record = json.loads(log.read_text(encoding="utf-8").strip())
    assert record["action"] == "slept"
    assert record["reason"] == "WAKE_REASON_PLUGGED_IN"


def test_notification_is_rate_limited_but_each_wake_is_logged(
    tmp_path: Path,
) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true")

    first, first_calls = _decide(state, log, wake, now=1_000)
    second, second_calls = _decide(state, log, wake, now=2_000)
    third, third_calls = _decide(state, log, wake, now=5_000)

    assert first == ["blocked|PLUGGED_IN|PLUGGED:true|screen off"]
    assert second == []
    assert third == ["blocked|PLUGGED_IN|PLUGGED:true|screen off"]
    assert first_calls == second_calls == third_calls == ["sleep"]
    assert len(log.read_text(encoding="utf-8").splitlines()) == 3


def test_gestures_are_blocked_but_tap_and_lift_are_allowed(
    tmp_path: Path,
) -> None:
    state, log = _state(tmp_path)

    gesture_events, gesture_calls = _decide(
        state, log, swg.Wake("WAKE_REASON_GESTURE", "GESTURE")
    )
    tap_events, tap_calls = _decide(
        state, log, swg.Wake("WAKE_REASON_TAP", "TAP"), now=2_000
    )
    lift_events, lift_calls = _decide(
        state, log, swg.Wake("WAKE_REASON_LIFT", "LIFT"), now=3_000
    )

    assert gesture_events == ["blocked|GESTURE|GESTURE|screen off"]
    assert tap_events == []
    assert lift_events == []
    assert gesture_calls == ["sleep"]
    assert tap_calls == lift_calls == []


def test_full_screen_alarm_keeps_the_screen_on(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake(
        "WAKE_REASON_APPLICATION", "com.android.systemui:full_screen_intent"
    )

    events, calls = _decide(state, log, wake)

    assert events == []
    assert calls == []
    record = json.loads(log.read_text(encoding="utf-8").strip())
    assert record["kind"] == "alarm"


def test_other_application_wake_is_slept(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_APPLICATION", "PowerManagerShellCommand")

    events, calls = _decide(state, log, wake)

    assert events == ["blocked|APPLICATION|PowerManagerShellCommand|screen off"]
    assert calls == ["sleep"]
    record = json.loads(log.read_text(encoding="utf-8").strip())
    assert record["kind"] == "application"


def test_unknown_wake_is_blocked_by_default(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_SOMETHING_NEW", "")

    events, calls = _decide(state, log, wake)

    assert events == ["blocked|SOMETHING_NEW||screen off"]
    assert calls == ["sleep"]


def test_vendor_fingerprint_unlock_is_allowed(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake(
        "WAKE_REASON_UNKNOWN", "android.policy:FINGERPRINT:finishCallBack:app"
    )

    events, calls = _decide(state, log, wake)

    assert events == []
    assert calls == []
    record = json.loads(log.read_text(encoding="utf-8").strip())
    assert record["kind"] == "user"


def test_tasker_screen_off_cap_is_five_per_minute(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true")

    events: list[list[str]] = []
    calls: list[str] = []
    for second in range(6):
        event, event_calls = _decide(
            state, log, wake, now=1_000 + second, notice_cooldown=0
        )
        events.append(event)
        calls.extend(event_calls)

    assert events[:5] == [
        ["blocked|PLUGGED_IN|PLUGGED:true|screen off"]
    ] * 5
    assert len(calls) == 5
    assert "rate" in events[5][0]

    later, later_calls = _decide(
        state, log, wake, now=1_061, notice_cooldown=0
    )

    assert later == ["blocked|PLUGGED_IN|PLUGGED:true|screen off"]
    assert later_calls == ["sleep"]


def test_dry_run_does_not_sleep(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true")

    events, calls = _decide(state, log, wake, dry_run=True)

    assert events == ["would-block|PLUGGED_IN|PLUGGED:true|screen on"]
    assert calls == []
    assert state["last_notice_at"] == 0.0


def test_user_wake_is_allowed_and_reported_only_on_request(
    tmp_path: Path,
) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_POWER_BUTTON", "android.policy:POWER")

    quiet, quiet_calls = _decide(state, log, wake)
    reported, reported_calls = _decide(state, log, wake, report=True)

    assert quiet == []
    assert reported == ["allowed|POWER_BUTTON|android.policy:POWER"]
    assert quiet_calls == reported_calls == []
    records = [
        json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["kind"] for record in records] == ["user", "user"]


def test_unreadable_log_fails_open_and_is_rate_limited(tmp_path: Path) -> None:
    state, log = _state(tmp_path)

    first, calls = _decide(state, log, None)
    second, _ = _decide(state, log, None, now=1_001)

    assert first == ["error|android|logcat|wake reason unavailable"]
    assert second == []
    assert calls == []
    assert state["last_error_at"] == 1_000


def test_sleep_failure_is_reported(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true")

    def failing_sleeper() -> tuple[bool, str]:
        return False, "input keyevent failed"

    events = swg.decide(
        state,
        wake,
        now=1_000,
        dry_run=False,
        report=False,
        notice_cooldown=3_600,
        sleeper=failing_sleeper,
        log_path=log,
    )

    assert events == ["error|android|sleep|input keyevent failed"]


def test_disabled_guard_does_nothing(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    state["enabled"] = False
    wake = swg.Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true")

    events, calls = _decide(state, log, wake)

    assert events == []
    assert calls == []
    assert not log.exists()


def test_cli_classify_honors_a_disabled_guard(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = swg.new_state()
    state["enabled"] = False
    state_path = tmp_path / "wake-guard.json"
    swg.save_state(state_path, state)
    log_path = tmp_path / "wake-reasons.jsonl"
    monkeypatch.setattr(
        "sys.stdin",
        type(
            "FakeStdin",
            (),
            {
                "read": lambda self: (
                    "PowerManagerService: Waking up from Dozing "
                    "(reason=WAKE_REASON_PLUGGED_IN, "
                    "details=android.server.power:PLUGGED:true)..."
                )
            },
        )(),
    )

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--stdin",
        ]
    )

    assert result == 0
    assert capsys.readouterr().out == ""
    assert not log_path.exists()


def test_disabled_classify_does_not_read_the_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    state = swg.new_state()
    state["enabled"] = False
    swg.save_state(state_path, state)

    def unexpected_collect(*args: object, **kwargs: object) -> tuple[str, str]:
        raise AssertionError("disabled guard read the log")

    monkeypatch.setattr(swg, "collect", unexpected_collect)

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--local",
        ]
    )

    assert result == 0
    assert not log_path.exists()


def test_cli_classify_stdin_blocks_plugged_in(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    monkeypatch.setattr(
        "sys.stdin",
        type(
            "FakeStdin",
            (),
            {
                "read": lambda self: (
                    "PowerManagerService: Waking up from Dozing "
                    "(reason=WAKE_REASON_PLUGGED_IN, "
                    "details=android.server.power:PLUGGED:true)..."
                )
            },
        )(),
    )

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--stdin",
        ]
    )

    assert result == 0
    assert "block|PLUGGED_IN|android.server.power:PLUGGED:true" in (
        capsys.readouterr().out
    )
    record = json.loads(log_path.read_text(encoding="utf-8").strip())
    assert record["action"] == "block"


def test_cli_classify_record_only_logs_each_wake_without_blocking(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    wake_line = (
        "PowerManagerService: Waking up from Dozing "
        "(reason=WAKE_REASON_PLUGGED_IN, "
        "details=android.server.power:PLUGGED:true)..."
    )
    monkeypatch.setattr(
        "sys.stdin",
        type("FakeStdin", (), {"read": lambda self: wake_line})(),
    )

    results = [
        swg.main(
            [
                "--state",
                str(state_path),
                "--log",
                str(log_path),
                "classify",
                "--stdin",
                "--record-only",
                "--now",
                "1000",
            ]
        )
        for _ in range(6)
    ]

    assert results == [0] * 6
    assert capsys.readouterr().out == ""
    records = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["action"] for record in records] == ["would-block"] * 6
    assert {record["kind"] for record in records} == {"machine"}


def test_cli_classify_stdin_reports_user_wake(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    monkeypatch.setattr(
        "sys.stdin",
        type(
            "FakeStdin",
            (),
            {
                "read": lambda self: (
                    "PowerManagerService: Waking up from Dozing "
                    "(reason=WAKE_REASON_POWER_BUTTON, details=android.policy:POWER)"
                )
            },
        )(),
    )

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--stdin",
            "--report",
        ]
    )

    assert result == 0
    assert "allow|user|POWER_BUTTON|android.policy:POWER" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        (
            "com.android.systemui:full_screen_intent",
            "allow|alarm|APPLICATION|com.android.systemui:full_screen_intent",
        ),
        (
            "PowerManagerShellCommand",
            "block|APPLICATION|PowerManagerShellCommand",
        ),
    ],
)
def test_cli_classify_stdin_handles_application_wakes(
    details: str,
    expected: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    wake_line = (
        "PowerManagerService: Waking up from Dozing "
        f"(reason=WAKE_REASON_APPLICATION, details={details})"
    )
    monkeypatch.setattr(
        "sys.stdin",
        type("FakeStdin", (), {"read": lambda self: wake_line})(),
    )

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--stdin",
            "--report",
        ]
    )

    assert result == 0
    assert expected in capsys.readouterr().out


def test_cli_sleep_uses_the_shell_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = swg.main(["sleep", "--shell", "true"])

    assert result == 0
    assert capsys.readouterr().out.strip() == "slept"


def test_unreadable_wake_is_logged_on_every_event(tmp_path: Path) -> None:
    state, log = _state(tmp_path)

    first, _ = _decide(state, log, None)
    second, _ = _decide(state, log, None, now=1_001)

    assert first == ["error|android|logcat|wake reason unavailable"]
    assert second == []
    records = [
        json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["kind"] for record in records] == ["unreadable", "unreadable"]
    assert [record["action"] for record in records] == [
        "failed-open",
        "failed-open",
    ]
    assert records[0]["reason"] == "unreadable"


def test_cli_classify_stdin_logs_unreadable_wake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_path = tmp_path / "wake-guard.json"
    log_path = tmp_path / "wake-reasons.jsonl"
    monkeypatch.setattr(
        "sys.stdin",
        type("FakeStdin", (), {"read": lambda self: "no wake here"})(),
    )

    result = swg.main(
        [
            "--state",
            str(state_path),
            "--log",
            str(log_path),
            "classify",
            "--stdin",
        ]
    )

    assert result == 0
    record = json.loads(log_path.read_text(encoding="utf-8").strip())
    assert record["reason"] == "unreadable"
    assert record["kind"] == "unreadable"


def test_week_label_uses_iso_weeks() -> None:
    assert swg.week_label(datetime(2026, 11, 29, 23, 0)) == "2026-W48"
    assert swg.week_label(datetime(2026, 11, 30, 0, 1)) == "2026-W49"


def _record(
    at: datetime,
    reason: str,
    details: str,
    kind: str,
) -> dict[str, object]:
    return {
        "at": at.timestamp(),
        "reason": reason,
        "details": details,
        "kind": kind,
        "action": "slept",
    }


def test_weekly_wake_summary_counts_non_user_wakes_per_week() -> None:
    monday = datetime(2026, 11, 23, 12, 0)
    records = [
        _record(
            monday,
            "WAKE_REASON_PLUGGED_IN",
            "android.server.power:PLUGGED:true",
            "machine",
        ),
        _record(
            monday + timedelta(minutes=5),
            "WAKE_REASON_PLUGGED_IN",
            "android.server.power:PLUGGED:true",
            "machine",
        ),
        _record(
            monday + timedelta(minutes=10),
            "WAKE_REASON_APPLICATION",
            "PowerManagerShellCommand",
            "application",
        ),
        _record(
            monday + timedelta(minutes=12),
            "WAKE_REASON_APPLICATION",
            "com.android.systemui:full_screen_intent",
            "alarm",
        ),
        _record(
            monday + timedelta(minutes=15),
            "WAKE_REASON_POWER_BUTTON",
            "android.policy:POWER",
            "user",
        ),
        _record(
            monday + timedelta(days=7),
            "WAKE_REASON_GESTURE",
            "android.policy:GESTURE",
            "machine",
        ),
    ]

    summary = swg.weekly_wake_summary(records)

    assert [week.week for week in summary] == ["2026-W49", "2026-W48"]
    assert summary[0].total == 1
    assert summary[0].wakes[0].reason == "WAKE_REASON_GESTURE"
    assert summary[1].total == 3
    assert [(tally.reason, tally.count) for tally in summary[1].wakes] == [
        ("WAKE_REASON_PLUGGED_IN", 2),
        ("WAKE_REASON_APPLICATION", 1),
    ]


def test_weekly_wake_summary_limits_to_recent_weeks() -> None:
    monday = datetime(2026, 11, 16, 12, 0)
    records = [
        _record(monday, "WAKE_REASON_LID", "LID", "machine"),
        _record(monday + timedelta(days=7), "WAKE_REASON_TILT", "TILT", "machine"),
    ]

    summary = swg.weekly_wake_summary(records, weeks=1)

    assert [week.week for week in summary] == ["2026-W48"]


def test_cli_stats_prints_only_non_user_wakes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    log_path = tmp_path / "wake-reasons.jsonl"
    monday = datetime(2026, 11, 23, 12, 0)
    records = [
        _record(monday, "WAKE_REASON_PLUGGED_IN", "PLUGGED:true", "machine"),
        _record(monday, "WAKE_REASON_POWER_BUTTON", "POWER", "user"),
    ]
    log_path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    result = swg.main(["--log", str(log_path), "stats"])

    output = capsys.readouterr().out
    assert result == 0
    assert "2026-W48  1 non-user wake" in output
    assert "WAKE_REASON_PLUGGED_IN" in output
    assert "WAKE_REASON_POWER_BUTTON" not in output


def test_cli_stats_json_groups_counts_per_week(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "wake-reasons.jsonl"
    monday = datetime(2026, 11, 23, 12, 0)
    records = [
        _record(monday, "WAKE_REASON_PLUGGED_IN", "PLUGGED:true", "machine"),
        _record(monday, "WAKE_REASON_PLUGGED_IN", "PLUGGED:true", "machine"),
        _record(
            monday,
            "WAKE_REASON_APPLICATION",
            "PowerManagerShellCommand",
            "application",
        ),
    ]
    log_path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    assert swg.main(["--log", str(log_path), "stats", "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "weeks": [
            {
                "week": "2026-W48",
                "total": 3,
                "wakes": [
                    {
                        "reason": "WAKE_REASON_PLUGGED_IN",
                        "details": "PLUGGED:true",
                        "count": 2,
                    },
                    {
                        "reason": "WAKE_REASON_APPLICATION",
                        "details": "PowerManagerShellCommand",
                        "count": 1,
                    },
                ],
            }
        ]
    }


def test_allow_reason_and_block_unknown_round_trip(tmp_path: Path) -> None:
    state_path = tmp_path / "wake-guard.json"

    assert (
        swg.main(
            [
                "--state",
                str(state_path),
                "allow-reason",
                "WAKE_REASON_HARDWARE_KEYBOARD",
            ]
        )
        == 0
    )
    assert (
        swg.main(["--state", str(state_path), "block-unknown", "false"]) == 0
    )

    state = swg.load_state(state_path)
    config = swg.guard_config(state)
    assert "WAKE_REASON_HARDWARE_KEYBOARD" in config.allow_reasons
    assert config.block_unknown is False
