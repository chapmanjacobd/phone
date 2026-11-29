#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the screen wake guard."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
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


def test_application_wake_keeps_alarms_and_calls_on(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_APPLICATION", "PowerManagerShellCommand")

    events, calls = _decide(state, log, wake)

    assert events == []
    assert calls == []


def test_unknown_wake_is_blocked_by_default(tmp_path: Path) -> None:
    state, log = _state(tmp_path)
    wake = swg.Wake("WAKE_REASON_SOMETHING_NEW", "")

    events, calls = _decide(state, log, wake)

    assert events == ["blocked|SOMETHING_NEW||screen off"]
    assert calls == ["sleep"]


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


def test_cli_sleep_uses_the_shell_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = swg.main(["sleep", "--shell", "true"])

    assert result == 0
    assert capsys.readouterr().out.strip() == "slept"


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
