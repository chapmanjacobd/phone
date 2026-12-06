#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for the screen-off battery drain helper."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from _support import load_script, tasker_common

sod = load_script("screen_off_drain", "screen_off_drain.py")


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(sod)
    assert failures == 0


def test_parse_power_and_charger_state() -> None:
    power = """\
  mWakefulness=Asleep
  mLastWakeTime=652456321 (1 ms ago)
  mLastSleepTime=650000000 (1830000 ms ago)
"""
    battery = """\
Current Battery Service state:
  AC powered: false
  USB powered: false
  Wireless powered: true
  Dock powered: false
  status: 3
"""

    assert sod.parse_wakefulness(power) == "Asleep"
    assert sod.parse_screen_off_seconds(power) == 1830.0
    assert sod.parse_charging(battery) is True
    assert sod.parse_charging("  AC powered: false") is None
    assert sod.parse_charging("  AC powered: true") is True
    assert sod.parse_charging("AC powered: false\nUSB powered: false") is False
    assert sod.parse_charging("") is None
    assert sod.parse_screen_off_mah(
        "(on battery, screen off/doze) cpu=1 mystery=99"
    ) == 1.0


def test_parse_screen_off_usage_ignores_subcategories() -> None:
    text = """\
  Estimated power use (mAh):
    Global
      (on battery, screen off/doze)
        cpu: 767 apps: 767 duration: 5h
    UID u0a450: 238 fg: 13.7 bg: 0.276
      screen=130 cpu=88.9 (33m) wakelock=3.07 (20m)
      (on battery, screen on) screen=130 cpu=17.8 (7m)
      (on battery, screen off/doze) cpu=24.5 (10m) cpu:bg=0.276 (6s) audio=14.5 (24m) wakelock=2.77 (18m)
    UID u0a201: 1237 fg: 3.16 bg: 2.69
      cpu=1225 (13h)
      (on battery, screen off/doze) cpu=120 (1h 21m) sensors=0.000059 wakelock=0.149 (7s)
"""

    assert sod.parse_usage(text) == {
        10450: 41.77,
        10201: 120.149,
    }


def test_parse_third_party_packages_and_media_players() -> None:
    packages = """\
package:com.example.music uid:10450
package:com.example.drain uid:10451
package:com.example.work uid:10452
"""
    players = """\
  players:
  AudioPlaybackConfiguration piid:13679 type:AudioTrack u/pid:10450/20540 state:started attr:AudioAttributes: usage=USAGE_MEDIA content=CONTENT_TYPE_UNKNOWN
  AudioPlaybackConfiguration piid:13680 type:AudioTrack u/pid:10451/20541 state:paused attr:AudioAttributes: usage=USAGE_MEDIA content=CONTENT_TYPE_UNKNOWN
  AudioPlaybackConfiguration piid:13681 type:SoundPool u/pid:10452/20542 state:started attr:AudioAttributes: usage=USAGE_ASSISTANCE_SONIFICATION
"""

    assert sod.parse_packages(packages) == {
        10450: "com.example.music",
        10451: "com.example.drain",
        10452: "com.example.work",
    }
    assert sod.active_media_uids(players) == {10450}


def test_parse_sections_keeps_each_collector_block() -> None:
    text = """\
##POWER
mWakefulness=Asleep
##BATTERY
AC powered: false
##PKGS
package:com.example uid:10450
"""

    assert sod.parse_sections(text) == {
        "POWER": "mWakefulness=Asleep\n",
        "BATTERY": "AC powered: false\n",
        "PKGS": "package:com.example uid:10450\n",
    }


def test_shell_prefixes_prefer_rish_when_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tasker_common.shutil, "which", lambda name: "/usr/bin/rish")
    assert sod.shell_prefixes(None) == [["/usr/bin/rish", "-c"], ["sh", "-c"]]
    assert sod.shell_prefixes("adb shell") == [["adb", "shell"]]

    monkeypatch.setattr(tasker_common.shutil, "which", lambda name: None)
    monkeypatch.setattr(tasker_common.Path, "home", lambda: Path("/nonexistent"))
    assert sod.shell_prefixes(None) == [["sh", "-c"]]


def test_find_rish_falls_back_to_home_bin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(tasker_common.shutil, "which", lambda name: None)
    monkeypatch.setattr(tasker_common.Path, "home", lambda: tmp_path)
    (tmp_path / "bin").mkdir()
    rish = tmp_path / "bin" / "rish"
    rish.write_text("", encoding="utf-8")

    assert tasker_common.find_rish() == str(rish)


def test_collect_fails_loudly_without_an_android_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tasker_common.shutil, "which", lambda name: None)

    output, diagnostic = sod.collect(sod.state_script(), marker="##POWER")

    assert output == ""
    assert "Shizuku" in diagnostic


def test_collect_keeps_output_written_to_stderr() -> None:
    output, diagnostic = sod.collect(
        "echo '##POWER'; echo 'mWakefulness=Asleep' >&2",
        shell="sh -c",
        marker="##POWER",
    )

    assert "mWakefulness=Asleep" in output
    assert diagnostic == ""


def test_collect_rejects_output_without_the_section_marker() -> None:
    output, diagnostic = sod.collect(
        "echo 'dumpsys is unavailable (is Shizuku running?)' >&2",
        shell="sh -c",
        marker="##POWER",
    )

    assert output == ""
    assert "dumpsys is unavailable" in diagnostic


def test_rish_is_retried_only_after_the_retry_window() -> None:
    state = sod.new_state()
    state["rish_retry_at"] = 2_800.0

    assert sod.rish_allowed(state, 1_000, None) is False
    assert sod.rish_allowed(state, 2_800, None) is True
    assert sod.rish_allowed(state, 1_000, "adb shell") is True


def test_failed_rish_is_cached_for_the_next_polls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    seen_shells: list[str | None] = []

    def fake_collect(args, *, need_usage):
        seen_shells.append(args.shell)
        return None, "connection blocked"

    monkeypatch.setattr(sod, "collect_observation", fake_collect)

    assert sod.main(["--state", str(state_path), "poll", "--now", "1000"]) == 0
    state = sod.load_state(state_path)
    assert state["rish_retry_at"] == 2_800.0

    assert sod.main(["--state", str(state_path), "poll", "--now", "2000"]) == 0
    assert seen_shells == [None, "sh -c"]


def test_a_successful_poll_clears_the_rish_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    state = sod.new_state()
    state["rish_retry_at"] = 2_800.0
    sod.save_state(state_path, state)
    monkeypatch.setattr(
        sod,
        "collect_observation",
        lambda args, *, need_usage: (
            _observation(screen_off_seconds=None, charging=True),
            "",
        ),
    )

    assert sod.main(["--state", str(state_path), "poll", "--now", "1000"]) == 0
    assert sod.load_state(state_path)["rish_retry_at"] is None


def _observation(
    *,
    screen_off_seconds: float | None = 1800.0,
    charging: bool = False,
    usage: dict[int, float] | None = None,
    packages: dict[int, str] | None = None,
    media_uids: set[int] | None = None,
    sampled: bool = True,
) -> sod.Observation:
    return sod.Observation(
        screen_off_seconds=screen_off_seconds,
        charging=charging,
        usage=usage or {},
        packages=packages or {},
        media_uids=media_uids or set(),
        sampled=sampled,
    )


def _check(
    state: dict[str, object],
    observation: sod.Observation,
    now: float,
    *,
    dry_run: bool = False,
    force: bool = False,
    config: sod.Configuration | None = None,
) -> tuple[sod.CheckResult, list[str]]:
    calls: list[str] = []

    def killer(package: str) -> tuple[bool, str]:
        calls.append(package)
        return True, ""

    result = sod.decide(
        state,
        observation,
        now=now,
        config=config or sod.Configuration(),
        killer=killer,
        force=force,
        dry_run=dry_run,
    )
    return result, calls


def _killed(
    state: dict[str, object],
    observation: sod.Observation,
    now: float,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> tuple[list[str], list[str]]:
    result, calls = _check(
        state, observation, now, dry_run=dry_run, force=force
    )
    return list(result.events), calls


def test_first_screen_off_poll_records_a_baseline() -> None:
    state = sod.new_state()

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=600,
            usage={10450: 2.0},
            packages={10450: "com.example.app"},
        ),
        now=10_000,
    )

    assert events == []
    assert calls == []
    assert state["sleep_started_at"] == 9_400
    assert state["baseline_at"] == 10_000
    assert state["baseline"] == {"com.example.app": 2.0}
    assert state["last_check_at"] is None


def test_charging_and_screen_on_clear_the_window() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 9_400.0
    state["baseline_at"] = 9_400.0
    state["baseline"] = {"com.example.app": 2.0}

    events, calls = _killed(
        state,
        _observation(screen_off_seconds=600, charging=True),
        now=10_000,
    )

    assert events == []
    assert calls == []
    assert state["sleep_started_at"] is None
    assert state["baseline_at"] is None
    assert state["baseline"] == {}

    state["sleep_started_at"] = 9_400.0
    state["baseline_at"] = 9_400.0
    state["baseline"] = {"com.example.app": 2.0}
    events, calls = _killed(
        state,
        _observation(screen_off_seconds=None),
        now=10_001,
    )

    assert events == []
    assert calls == []
    assert state["sleep_started_at"] is None


def test_waits_for_thirty_minutes_before_counting() -> None:
    state = sod.new_state()
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={10450: 1.0},
            packages={10450: "com.example.app"},
        ),
        now=10_000,
    )

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=600,
            usage={10450: 20.0},
            packages={10450: "com.example.app"},
        ),
        now=10_600,
    )

    assert events == []
    assert calls == []
    assert state["last_check_at"] is None


def test_stops_the_top_third_party_drainer_after_the_window() -> None:
    state = sod.new_state()
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={
                10450: 100.0,
                10451: 5.0,
                10452: 1.0,
                1000: 500.0,
            },
            packages={
                10450: "com.example.drain",
                10451: "com.example.normal",
                10452: "com.example.media",
            },
        ),
        now=10_000,
    )

    observation = _observation(
        screen_off_seconds=1860,
        usage={
            10450: 112.5,
            10451: 5.5,
            10452: 30.0,
            1000: 900.0,
        },
        packages={
            10450: "com.example.drain",
            10451: "com.example.normal",
            10452: "com.example.media",
        },
        media_uids={10452},
    )
    events, calls = _killed(state, observation, now=11_860)

    assert events == ["killed|com.example.drain|screen-off|12.5 mAh in 31m"]
    assert calls == ["com.example.drain"]
    assert state["baseline"] == {
        "com.example.drain": 112.5,
        "com.example.normal": 5.5,
        "com.example.media": 30.0,
    }
    assert state["last_check_at"] == 11_860


def test_each_app_reports_its_drain_and_action() -> None:
    state = sod.new_state()
    state["allowlist"] = ["com.example.keep"]
    packages = {
        10450: "com.example.drain",
        10451: "com.example.quiet",
        10452: "com.example.keep",
        10453: "com.example.playback",
        10454: "com.example.new",
    }
    initial = {uid: package for uid, package in packages.items() if uid != 10454}
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={uid: 0.0 for uid in initial},
            packages=initial,
        ),
        now=10_000,
    )

    result, calls = _check(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={
                10450: 12.5,
                10451: 1.0,
                10452: 20.0,
                10453: 20.0,
                10454: 8.0,
            },
            packages=packages,
            media_uids={10453},
        ),
        now=11_860,
    )

    assert calls == ["com.example.drain"]
    assert list(result.events) == [
        "killed|com.example.drain|screen-off|12.5 mAh in 31m"
    ]
    apps = {app.package: app for app in result.apps}
    drain = apps["com.example.drain"]
    assert (drain.total_mah, drain.delta_mah, drain.protected, drain.action) == (
        12.5,
        12.5,
        False,
        "killed",
    )
    quiet = apps["com.example.quiet"]
    assert (quiet.total_mah, quiet.delta_mah, quiet.action) == (
        1.0,
        1.0,
        "below-threshold",
    )
    assert apps["com.example.keep"].action == "protected"
    assert apps["com.example.playback"].action == "protected"
    new = apps["com.example.new"]
    assert (new.total_mah, new.delta_mah, new.action) == (8.0, None, "new")


def test_apps_over_the_kill_limit_are_reported_as_deferred() -> None:
    state = sod.new_state()
    packages = {
        10450: "com.example.first",
        10451: "com.example.second",
        10452: "com.example.third",
    }
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={uid: 0.0 for uid in packages},
            packages=packages,
        ),
        now=10_000,
    )

    result, calls = _check(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={10450: 12.0, 10451: 11.0, 10452: 10.0},
            packages=packages,
        ),
        now=11_860,
        config=sod.Configuration(max_kills=1),
    )

    assert calls == ["com.example.first"]
    assert [(app.package, app.action) for app in result.apps] == [
        ("com.example.first", "killed"),
        ("com.example.second", "deferred"),
        ("com.example.third", "deferred"),
    ]


def test_allowlist_and_media_are_never_stopped() -> None:
    state = sod.new_state()
    state["allowlist"] = sorted(set(sod.DEFAULT_ALLOWLIST) | {"com.example.keep"})
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={10450: 100.0, 10451: 100.0},
            packages={
                10450: "com.example.keep",
                10451: "com.example.playback",
            },
        ),
        now=10_000,
    )

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={10450: 150.0, 10451: 150.0},
            packages={
                10450: "com.example.keep",
                10451: "com.example.playback",
            },
            media_uids={10451},
        ),
        now=11_860,
    )

    assert events == []
    assert calls == []


def test_real_default_allowlist_protects_terminals_tools_and_clock() -> None:
    state = sod.new_state()
    packages = {
        10501: "com.termux",
        10502: "com.termux.api",
        10503: "com.termux.tasker",
        10504: "com.termux.boot",
        10505: "moe.shizuku.privileged.api",
        10506: "net.dinglisch.android.taskerm",
        10507: "com.chiller3.basicsync",
        10508: "com.tailscale.ipn",
        10509: "com.android.deskclock",
    }
    baseline = {uid: 1.0 for uid in packages}
    _killed(
        state,
        _observation(screen_off_seconds=0, usage=baseline, packages=packages),
        now=10_000,
    )

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={uid: 101.0 for uid in packages},
            packages=packages,
        ),
        now=11_860,
    )

    assert events == []
    assert calls == []


def test_below_threshold_and_unmapped_uids_are_ignored() -> None:
    state = sod.new_state()
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={10450: 100.0, 1000: 100.0},
            packages={10450: "com.example.app"},
        ),
        now=10_000,
    )

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={10450: 104.0, 1000: 500.0},
            packages={10450: "com.example.app"},
        ),
        now=11_860,
    )

    assert events == []
    assert calls == []


def test_a_missed_screen_on_resets_the_window_instead_of_killing() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 0.0
    state["baseline_at"] = 0.0
    state["baseline"] = {"com.example.app": 100.0}
    state["last_check_at"] = 0.0

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=300,
            usage={10450: 200.0},
            packages={10450: "com.example.app"},
        ),
        now=10_000,
    )

    assert events == []
    assert calls == []
    assert state["sleep_started_at"] == 9_700
    assert state["baseline_at"] == 10_000
    assert state["baseline"] == {"com.example.app": 200.0}
    assert state["last_check_at"] is None


def test_force_dry_run_reports_without_changing_state(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain-test-state.json"
    input_path = tmp_path / "screen-off-drain-test-input.txt"
    input_path.write_text(
        """\
##POWER
mWakefulness=Asleep
mLastSleepTime=1 (600000 ms ago)
##BATTERY
AC powered: false
USB powered: false
##USAGE
    UID u0a450: 238
      (on battery, screen off/doze) cpu=12.5 wakelock=0.5
##PLAYERS
##PKGS
package:com.example.app uid:10450
""",
        encoding="utf-8",
    )

    result = sod.main(
        [
            "--state",
            str(state_path),
            "poll",
            "--input",
            str(input_path),
            "--force",
            "--dry-run",
            "--min-mah",
            "1",
            "--now",
            "10000",
        ]
    )

    assert result == 0
    assert "would-kill|com.example.app|screen-off|13.0 mAh cumulative" in (
        capsys.readouterr().out
    )
    assert not state_path.exists()


def test_poll_appends_a_check_record(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain-test-state.json"
    input_path = tmp_path / "screen-off-drain-test-input.txt"
    input_path.write_text(
        """\
##POWER
mWakefulness=Asleep
mLastSleepTime=1 (600000 ms ago)
##BATTERY
AC powered: false
USB powered: false
##USAGE
    UID u0a450: 238
      (on battery, screen off/doze) cpu=12.5 wakelock=0.5
##PLAYERS
##PKGS
package:com.example.app uid:10450
""",
        encoding="utf-8",
    )

    result = sod.main(
        [
            "--state",
            str(state_path),
            "poll",
            "--input",
            str(input_path),
            "--force",
            "--dry-run",
            "--min-mah",
            "1",
            "--now",
            "10000",
        ]
    )

    assert result == 0
    capsys.readouterr()
    records = [
        json.loads(line)
        for line in sod.log_path(state_path).read_text(encoding="utf-8").splitlines()
    ]
    assert len(records) == 1
    record = records[0]
    assert record["at"] == 10_000
    assert record["dry_run"] is True
    assert record["force"] is True
    assert record["screen_off_seconds"] == 600.0
    assert any(
        event.startswith("would-kill|com.example.app|") for event in record["events"]
    )


def test_poll_logs_every_app_seen_in_the_sample(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    input_path = tmp_path / "screen-off-drain-input.txt"
    input_path.write_text(
        """\
##POWER
mWakefulness=Asleep
mLastSleepTime=1 (600000 ms ago)
##BATTERY
AC powered: false
USB powered: false
##USAGE
    UID u0a450: 20
      (on battery, screen off/doze) cpu=13.0
    UID u0a451: 2
      (on battery, screen off/doze) cpu=1.5
##PLAYERS
##PKGS
package:com.example.drain uid:10450
package:com.example.quiet uid:10451
""",
        encoding="utf-8",
    )

    assert sod.main(
        [
            "--state",
            str(state_path),
            "poll",
            "--input",
            str(input_path),
            "--force",
            "--dry-run",
            "--min-mah",
            "5",
            "--now",
            "10000",
        ]
    ) == 0
    capsys.readouterr()

    record = json.loads(sod.log_path(state_path).read_text(encoding="utf-8"))
    assert record["apps"] == [
        {
            "action": "would-kill",
            "delta_mah": 13.0,
            "package": "com.example.drain",
            "protected": False,
            "total_mah": 13.0,
        },
        {
            "action": "below-threshold",
            "delta_mah": 1.5,
            "package": "com.example.quiet",
            "protected": False,
            "total_mah": 1.5,
        },
    ]


def test_poll_does_not_log_a_check_that_did_not_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    monkeypatch.setattr(
        sod,
        "collect_observation",
        lambda args, *, need_usage: (
            _observation(screen_off_seconds=None, charging=True),
            "",
        ),
    )

    assert sod.main(["--state", str(state_path), "poll", "--now", "1000"]) == 0
    assert not sod.log_path(state_path).exists()


def test_history_prints_recent_checks(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    history = sod.log_path(state_path)
    history.write_text('{"at": 1}\n{"at": 2}\n', encoding="utf-8")

    assert sod.main(["--state", str(state_path), "history", "1"]) == 0

    assert json.loads(capsys.readouterr().out) == {"at": 2}


def test_collector_failure_is_logged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    monkeypatch.setattr(
        sod,
        "collect_observation",
        lambda args, *, need_usage: (None, "boom"),
    )

    assert sod.main(["--state", str(state_path), "poll", "--now", "1000"]) == 0

    record = json.loads(sod.log_path(state_path).read_text(encoding="utf-8"))
    assert record["error"] == "boom"


def test_built_in_allowlist_survives_an_older_state(tmp_path: Path) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    state = sod.new_state()
    state["allowlist"] = ["com.example.app"]
    sod.save_state(state_path, state)

    loaded = sod.load_state(state_path)
    assert "com.android.deskclock" in sod.allowlist(loaded)
    assert sod.main(
        ["--state", str(state_path), "unallow", "com.android.deskclock"]
    ) == 1
    assert "com.android.deskclock" in sod.allowlist(sod.load_state(state_path))


def test_allow_and_reset_round_trip(tmp_path: Path) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    assert sod.main(["--state", str(state_path), "allow", "com.example.app"]) == 0

    state = sod.load_state(state_path)
    assert "com.example.app" in state["allowlist"]
    state["rish_retry_at"] = 999.0
    sod.save_state(state_path, state)

    assert sod.main(["--state", str(state_path), "reset"]) == 0
    state = sod.load_state(state_path)
    assert state["sleep_started_at"] is None
    assert state["baseline_at"] is None
    assert state["baseline"] == {}
    assert state["rish_retry_at"] is None

    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["allowlist"] == ["com.example.app"]
    assert "com.example.app" in sod.allowlist(state)
    assert set(sod.DEFAULT_ALLOWLIST) <= sod.allowlist(state)


def test_later_checks_report_only_the_measured_window() -> None:
    state = sod.new_state()
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={10450: 0.0},
            packages={10450: "com.example.app"},
        ),
        now=10_000,
    )

    events, _ = _killed(
        state,
        _observation(
            screen_off_seconds=1800,
            usage={10450: 6.0},
            packages={10450: "com.example.app"},
        ),
        now=11_800,
    )
    assert events == ["killed|com.example.app|screen-off|6.0 mAh in 30m"]

    events, _ = _killed(
        state,
        _observation(
            screen_off_seconds=3600,
            usage={10450: 12.0},
            packages={10450: "com.example.app"},
        ),
        now=13_600,
    )

    assert events == ["killed|com.example.app|screen-off|6.0 mAh in 30m"]


def test_force_requires_dry_run(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"

    assert sod.main(["--state", str(state_path), "poll", "--force"]) == 2

    assert "add --dry-run" in capsys.readouterr().out
    assert not state_path.exists()


def test_force_with_a_baseline_reports_the_last_check_window() -> None:
    state = sod.new_state()
    state["baseline_at"] = 10_000.0
    state["baseline"] = {"com.example.app": 10.0}
    state["last_check_at"] = 11_000.0

    events, _ = _killed(
        state,
        _observation(
            screen_off_seconds=2000,
            usage={10450: 16.0},
            packages={10450: "com.example.app"},
        ),
        now=11_300,
        force=True,
        dry_run=True,
    )

    assert events == ["would-kill|com.example.app|screen-off|6.0 mAh in 5m"]


def test_incomplete_usage_data_is_an_error_not_a_baseline_reset() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 9_400.0
    state["baseline_at"] = 9_400.0
    state["baseline"] = {"com.example.app": 5.0}

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1800,
            usage={10450: 50.0},
            packages={},
        ),
        now=11_200,
    )

    assert calls == []
    assert state["baseline"] == {"com.example.app": 5.0}
    assert state["last_check_at"] is None
    assert len(events) == 1
    assert events[0].startswith("error|android|collector|")


def test_collect_observation_skips_usage_for_a_cheap_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_collect(script: str, **_kwargs) -> tuple[str, str]:
        calls.append("usage" if "##USAGE" in script else "state")
        return (
            (
                "##POWER\nmWakefulness=Asleep\n"
                "mLastSleepTime=1 (600000 ms ago)\n"
                "##BATTERY\nAC powered: false\nUSB powered: false\n"
            ),
            "",
        )

    monkeypatch.setattr(sod, "collect", fake_collect)
    args = sod.build_parser().parse_args(["poll", "--shell", "sh -c"])

    observation, diagnostic = sod.collect_observation(args, need_usage=False)

    assert calls == ["state"]
    assert diagnostic == ""
    assert observation is not None
    assert observation.sampled is False


def test_dry_run_collector_failure_does_not_write_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    monkeypatch.setattr(sod, "collect", lambda *_args, **_kwargs: ("", "boom"))

    result = sod.main(
        ["--state", str(state_path), "poll", "--dry-run", "--now", "1000"]
    )

    assert result == 0
    assert not state_path.exists()


def test_collect_observation_rejects_missing_charger_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_collect(
        script: str,
        *,
        shell: str | None = None,
        timeout: float = 20.0,
        marker: str = "",
    ) -> tuple[str, str]:
        return (
            (
                "##POWER\nmWakefulness=Asleep\n"
                "mLastSleepTime=1 (600000 ms ago)\n"
                "##BATTERY\n"
            ),
            "",
        )

    monkeypatch.setattr(sod, "collect", fake_collect)
    args = sod.build_parser().parse_args(["poll", "--shell", "sh -c"])

    observation, diagnostic = sod.collect_observation(args, need_usage=False)

    assert observation is None
    assert "charger" in diagnostic


def test_collect_observation_rejects_missing_player_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_collect(
        script: str,
        *,
        shell: str | None = None,
        timeout: float = 20.0,
        marker: str = "",
    ) -> tuple[str, str]:
        if "##USAGE" in script:
            return (
                (
                    "##USAGE\n"
                    "    UID u0a450: 1\n"
                    "      (on battery, screen off/doze) cpu=1\n"
                    "##PLAYERS\n"
                    "PLAYERS_ERROR\n"
                    "##PKGS\n"
                    "package:com.example.app uid:10450\n"
                ),
                "",
            )
        return (
            (
                "##POWER\nmWakefulness=Asleep\nmLastSleepTime=1 (600000 ms ago)\n"
                "##BATTERY\nAC powered: false\nUSB powered: false\n"
            ),
            "",
        )

    monkeypatch.setattr(sod, "collect", fake_collect)
    args = sod.build_parser().parse_args(["poll", "--shell", "sh -c"])

    observation, diagnostic = sod.collect_observation(args, need_usage=True)

    assert observation is None
    assert "player" in diagnostic


def test_collect_observation_rejects_data_without_packages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_collect(
        script: str,
        *,
        shell: str | None = None,
        timeout: float = 20.0,
        marker: str = "",
    ) -> tuple[str, str]:
        if "##USAGE" in script:
            return (
                (
                    "##USAGE\n"
                    "    UID u0a450: 1\n"
                    "      (on battery, screen off/doze) cpu=1\n"
                    "##PLAYERS\n"
                    "##PKGS\n"
                ),
                "",
            )
        return (
            (
                "##POWER\nmWakefulness=Asleep\nmLastSleepTime=1 (600000 ms ago)\n"
                "##BATTERY\nAC powered: false\nUSB powered: false\n"
            ),
            "",
        )

    monkeypatch.setattr(sod, "collect", fake_collect)
    args = sod.build_parser().parse_args(["poll", "--shell", "sh -c"])

    observation, diagnostic = sod.collect_observation(args, need_usage=True)

    assert observation is None
    assert "third-party packages" in diagnostic


def test_cmd_poll_samples_usage_only_when_the_window_is_due(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    calls: list[bool] = []
    cheap = _observation(screen_off_seconds=600, sampled=False)
    full = _observation(
        screen_off_seconds=600,
        usage={10450: 1.0},
        packages={10450: "com.example.app"},
    )

    def fake_collect(
        args: argparse.Namespace, *, need_usage: bool
    ) -> tuple[sod.Observation, str]:
        calls.append(need_usage)
        return (full if need_usage else cheap), ""

    monkeypatch.setattr(sod, "collect_observation", fake_collect)
    state = sod.new_state()
    state["sleep_started_at"] = 9_400.0
    state["baseline_at"] = 9_400.0
    sod.save_state(state_path, state)

    assert (
        sod.main(["--state", str(state_path), "poll", "--now", "10000", "--dry-run"])
        == 0
    )
    assert calls == [False]

    calls.clear()
    state["baseline_at"] = 8_200.0
    sod.save_state(state_path, state)

    assert (
        sod.main(["--state", str(state_path), "poll", "--now", "10000", "--dry-run"])
        == 0
    )
    assert calls == [False, True]


def test_unreadable_state_starts_a_fresh_window(tmp_path: Path) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    state_path.write_text("{not json", encoding="utf-8")

    state = sod.load_state(state_path)

    assert state["baseline_at"] is None
    assert state["baseline"] == {}


def test_ranking_prints_screen_off_mah_per_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_collect(
        args: argparse.Namespace, *, need_usage: bool
    ) -> tuple[sod.Observation, str]:
        return (
            _observation(
                usage={10450: 12.5, 10451: 1.0},
                packages={10450: "com.example.drain", 10451: "com.example.quiet"},
            ),
            "",
        )

    monkeypatch.setattr(sod, "collect_observation", fake_collect)

    assert sod.main(["ranking", "--min-mah", "2"]) == 0

    assert capsys.readouterr().out == "com.example.drain\t12.50\n"


def test_a_package_installed_mid_window_is_seeded_without_a_kill() -> None:
    state = sod.new_state()
    _killed(
        state,
        _observation(
            screen_off_seconds=0,
            usage={10450: 1.0},
            packages={10450: "com.example.old"},
        ),
        now=10_000,
    )

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1860,
            usage={10450: 2.0, 10451: 80.0},
            packages={10450: "com.example.old", 10451: "com.example.new"},
        ),
        now=11_860,
    )

    assert events == []
    assert calls == []
    assert state["baseline"]["com.example.new"] == 80.0


def test_battery_counters_going_backwards_rearm_the_window() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 9_000.0
    state["baseline_at"] = 9_500.0
    state["baseline"] = {"com.example.app": 100.0}

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=2860,
            usage={10450: 2.0},
            packages={10450: "com.example.app"},
        ),
        now=11_860,
    )

    assert events == []
    assert calls == []
    assert state["baseline"] == {"com.example.app": 2.0}
    assert state["baseline_at"] == 11_860
    assert state["last_check_at"] is None


def test_a_failed_kill_keeps_the_old_baseline_for_a_retry() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 9_000.0
    state["baseline_at"] = 9_500.0
    state["baseline"] = {"com.example.app": 0.0}

    def failing(package: str) -> tuple[bool, str]:
        return False, "blocked"

    result = sod.decide(
        state,
        _observation(
            screen_off_seconds=2860,
            usage={10450: 6.0},
            packages={10450: "com.example.app"},
        ),
        now=11_860,
        config=sod.Configuration(),
        killer=failing,
    )

    assert list(result.events) == ["error|com.example.app|kill_failed|blocked"]
    assert [(app.package, app.action) for app in result.apps] == [
        ("com.example.app", "kill-failed")
    ]
    assert state["baseline"] == {"com.example.app": 0.0}
    assert state["last_check_at"] == 11_860


def test_a_backwards_clock_rearms_instead_of_waiting_forever() -> None:
    state = sod.new_state()
    state["sleep_started_at"] = 9_000.0
    state["baseline_at"] = 10_000.0
    state["baseline"] = {"com.example.app": 1.0}

    events, calls = _killed(
        state,
        _observation(
            screen_off_seconds=1_000,
            usage={10450: 2.0},
            packages={10450: "com.example.app"},
        ),
        now=9_000,
    )

    assert events == []
    assert calls == []
    assert state["baseline_at"] == 9_000


def test_input_failure_does_not_arm_the_rish_backoff(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    input_path = tmp_path / "broken.txt"
    input_path.write_text("##POWER\n", encoding="utf-8")

    assert sod.main(
        [
            "--state",
            str(state_path),
            "poll",
            "--input",
            str(input_path),
            "--now",
            "1000",
        ]
    ) == 0

    assert sod.load_state(state_path)["rish_retry_at"] is None


def test_a_newer_state_version_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_path = tmp_path / "screen-off-drain.json"
    state_path.write_text('{"version": 99}', encoding="utf-8")

    assert sod.main(["--state", str(state_path), "poll", "--now", "1000"]) == 1

    assert capsys.readouterr().out.startswith("error|state|")


@pytest.mark.parametrize(
    "arguments",
    [
        ["poll", "--min-mah", "nan"],
        ["poll", "--max-kills", "-1"],
        ["poll", "--min-idle", "-1"],
    ],
)
def test_invalid_numeric_arguments_are_rejected(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        sod.main([*arguments, "--dry-run"])
