#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for the per-device Bluetooth volume memory helper."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).parents[2]
_FUNCTION = _REPO / ".config" / "fish" / "functions" / "bt.volume.fish"
_FISH = shutil.which("fish")

_FAKE_VOLUME = """\
#!/bin/sh
if [ "$#" -eq 0 ]; then
    value=0
    if [ -z "$BT_VOLUME_READ_NOTIFICATION" ] && [ -s "$FAKE_TERMUX_VOLUME_READS" ]; then
        value=$(head -n 1 "$FAKE_TERMUX_VOLUME_READS")
        sed -i '1d' "$FAKE_TERMUX_VOLUME_READS"
    fi
    printf '[{"stream":"music","volume":%s,"max_volume":30},{"stream":"notification","volume":3,"max_volume":15}]\\n' "$value"
else
    if [ "$1" = "notification" ]; then
        printf '%s\\n' "$*" >> "$FAKE_TERMUX_NOTIFICATION_LOG"
    else
        printf '%s\\n' "$*" >> "$FAKE_TERMUX_VOLUME_LOG"
    fi
fi
"""

_FAKE_DUMPSYS = """\
#!/bin/sh
if [ "$1" != "audio" ]; then
    exit 1
fi
state=local
if [ -z "$BT_VOLUME_READ_NOTIFICATION" ] && [ -s "$FAKE_DUMPSYS_STATES" ]; then
    state=$(head -n 1 "$FAKE_DUMPSYS_STATES")
    if [ "$(wc -l < "$FAKE_DUMPSYS_STATES")" -gt 1 ]; then
        sed -i '1d' "$FAKE_DUMPSYS_STATES"
    fi
fi
case "$state" in
    bluetooth) route='bt_a2dp(80)' ;;
    *) route='speaker(2)' ;;
esac
printf '%s\\n' \\
    'Stream volumes (device: index)' \\
    '- STREAM_MUSIC:' \\
    '   Muted: false' \\
    '   Min: 0' \\
    '   Max: 30' \\
    '   streamVolume:15' \\
    '   Current: 1 (earpiece): 20, 2 (speaker): 18, 20 (bt_sco_hs): 20, 80 (bt_a2dp): 17, 40000000 (default): 20' \\
    "   Devices: $route" \\
    '   Volume Group: AUDIO_STREAM_MUSIC'
"""

_FAKE_AUDIO_INFO = """\
#!/bin/sh
state=local
if [ -s "$FAKE_AUDIO_INFO_STATES" ]; then
    state=$(head -n 1 "$FAKE_AUDIO_INFO_STATES")
    if [ "$(wc -l < "$FAKE_AUDIO_INFO_STATES")" -gt 1 ]; then
        sed -i '1d' "$FAKE_AUDIO_INFO_STATES"
    fi
fi
case "$state" in
    bluetooth) value=true ;;
    *) value=false ;;
esac
printf '{"BLUETOOTH_A2DP_IS_ON":%s}\\n' "$value"
"""


def _install_fake_volume(tmp_path: Path, reads: list[str]) -> None:
    """Put a scripted ``termux-volume`` first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "termux-volume"
    fake.write_text(_FAKE_VOLUME)
    fake.chmod(0o755)
    (tmp_path / "volume-reads").write_text("\n".join(reads) + "\n")
    (tmp_path / "volume.log").write_text("")
    (tmp_path / "notification-volume.log").write_text("")


def _install_fake_dumpsys(tmp_path: Path, states: list[str]) -> None:
    """Put a scripted ``dumpsys audio`` first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "dumpsys"
    fake.write_text(_FAKE_DUMPSYS)
    fake.chmod(0o755)
    (tmp_path / "dumpsys-states").write_text("\n".join(states) + "\n")


def _install_fake_audio_info(tmp_path: Path, states: list[str]) -> None:
    """Put a scripted ``termux-audio-info`` first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "termux-audio-info"
    fake.write_text(_FAKE_AUDIO_INFO)
    fake.chmod(0o755)
    (tmp_path / "audio-info-states").write_text("\n".join(states) + "\n")


def _set_reads(tmp_path: Path, reads: list[str]) -> None:
    (tmp_path / "volume-reads").write_text("\n".join(reads) + "\n")


def _volume_log(tmp_path: Path) -> list[str]:
    return (tmp_path / "volume.log").read_text().splitlines()


def _notification_volume_log(tmp_path: Path) -> list[str]:
    return (tmp_path / "notification-volume.log").read_text().splitlines()


def _run(
    tmp_path: Path,
    *arguments: str,
    hour: str = "12",
    minute: str = "00",
) -> subprocess.CompletedProcess[str]:
    """Run ``bt.volume`` with an isolated state directory."""
    assert _FISH is not None
    environment = os.environ | {
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path),
        "BT_VOLUME_HOUR": hour,
        "BT_VOLUME_MINUTE": minute,
        "BT_VOLUME_POLL_ATTEMPTS": "3",
        "BT_VOLUME_POLL_INTERVAL": "0",
        "FAKE_TERMUX_VOLUME_LOG": str(tmp_path / "volume.log"),
        "FAKE_TERMUX_NOTIFICATION_LOG": str(tmp_path / "notification-volume.log"),
        "FAKE_TERMUX_VOLUME_READS": str(tmp_path / "volume-reads"),
        "FAKE_DUMPSYS_STATES": str(tmp_path / "dumpsys-states"),
        "FAKE_AUDIO_INFO_STATES": str(tmp_path / "audio-info-states"),
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
    }
    command = f"source {shlex.quote(str(_FUNCTION))}; bt.volume {shlex.join(arguments)}"
    return subprocess.run(
        [_FISH, "-c", command],
        capture_output=True,
        check=False,
        env=environment,
        text=True,
    )


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_unknown_device_uses_default_volume(tmp_path: Path) -> None:
    result = _run(tmp_path, "get", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert result.stdout.strip() == "12"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_set_and_get_volume_normalizes_mac_case(tmp_path: Path) -> None:
    assert _run(tmp_path, "set", "aa:bb:cc:dd:ee:ff", "26").returncode == 0

    result = _run(tmp_path, "get", "AA:BB:CC:DD:EE:FF")

    assert result.stdout.strip() == "26"
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state == {"AA:BB:CC:DD:EE:FF": 26}


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        ("22", "19", "26"),
        ("22", "20", "5"),
        ("02", "00", "5"),
        ("06", "59", "5"),
        ("07", "00", "26"),
    ],
)
def test_scheduled_quiet_window_caps_restored_volume(
    tmp_path: Path, hour: str, minute: str, expected: str
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")

    result = _run(
        tmp_path, "get", "AA:BB:CC:DD:EE:FF", hour=hour, minute=minute
    )

    assert result.stdout.strip() == expected


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_speaker_volume_follows_scheduled_quiet_window(tmp_path: Path) -> None:
    assert _run(tmp_path, "speaker", hour="22", minute="19").stdout.strip() == "12"
    assert _run(tmp_path, "speaker", hour="22", minute="20").stdout.strip() == "5"
    assert _run(tmp_path, "speaker", hour="07").stdout.strip() == "12"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_set_clamps_to_media_maximum(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "99")

    assert _run(tmp_path, "get", "AA:BB:CC:DD:EE:FF").stdout.strip() == "30"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_set_rejects_non_integer(tmp_path: Path) -> None:
    result = _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "loud")

    assert result.returncode != 0
    assert "integer" in result.stderr


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_list_prints_sorted_state(tmp_path: Path) -> None:
    _run(tmp_path, "set", "BB:BB:BB:BB:BB:BB", "7")
    _run(tmp_path, "set", "AA:AA:AA:AA:AA:AA", "26")

    result = _run(tmp_path, "list")

    assert json.loads(result.stdout) == {
        "AA:AA:AA:AA:AA:AA": 26,
        "BB:BB:BB:BB:BB:BB": 7,
    }


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_invalid_bluetooth_address_is_rejected(tmp_path: Path) -> None:
    result = _run(tmp_path, "get", "not-a-mac")

    assert result.returncode == 1
    assert "invalid Bluetooth address" in result.stderr


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_a_corrupt_stored_value_falls_back_to_the_default(tmp_path: Path) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"AA:BB:CC:DD:EE:FF": "loud"}))

    result = _run(tmp_path, "get", "AA:BB:CC:DD:EE:FF")

    assert result.stdout.strip() == "12"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_mutes_then_restores_the_remembered_level(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state == {
        "AA:BB:CC:DD:EE:FF": 26,
        "connected": "AA:BB:CC:DD:EE:FF",
        "notification_speaker": 3,
        "phase": "connected",
        "speaker": 18,
    }
    assert _notification_volume_log(tmp_path) == ["notification 15"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_restores_after_the_poll_times_out(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "0", "0", "0", "0"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path)[-1] == "music 26"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_does_not_run_twice_for_the_same_device(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")
    _set_reads(tmp_path, ["26"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_ignores_a_non_audio_device(tmp_path: Path) -> None:
    _install_fake_volume(tmp_path, [])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF", "Wearable")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == []
    assert not (tmp_path / "tasker" / "bt-volume.json").exists()


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
@pytest.mark.parametrize(
    "device_class", ["Audio/Video", "audio/video", "1024", "0x400"]
)
def test_connect_accepts_audio_device_classes(
    tmp_path: Path, device_class: str
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF", device_class)

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_manages_a_seeded_non_audio_device(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF", "Wearable")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_with_a_zero_target_does_not_poll(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "0")
    _install_fake_volume(tmp_path, ["18"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["phase"] == "connected"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_resumes_an_interrupted_connection_without_losing_speaker_state(
    tmp_path: Path,
) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(
        json.dumps(
            {
                "AA:BB:CC:DD:EE:FF": 26,
                "connected": "AA:BB:CC:DD:EE:FF",
                "phase": "connecting",
                "speaker": 18,
            }
        )
    )
    _install_fake_volume(tmp_path, ["0", "26"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]
    state_data = json.loads(state.read_text())
    assert state_data["speaker"] == 18
    assert state_data["phase"] == "connected"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_saves_the_device_level_and_restores_the_prior_speaker_level(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")
    _set_reads(tmp_path, ["22", "0"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26", "music 18"]
    assert _notification_volume_log(tmp_path) == ["notification 15", "notification 3"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["AA:BB:CC:DD:EE:FF"] == 22


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_caps_the_restored_speaker_level_during_quiet_hours(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["20", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF", hour="22")
    _set_reads(tmp_path, ["26", "0"])

    _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF", hour="23")

    assert _volume_log(tmp_path)[-1] == "music 5"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_after_the_route_switched_keeps_the_remembered_level(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")
    _set_reads(tmp_path, ["0", "0"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["AA:BB:CC:DD:EE:FF"] == 26
    assert _volume_log(tmp_path)[-1] == "music 18"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_without_a_tracked_connection_is_a_noop(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["26", "0"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == []
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["AA:BB:CC:DD:EE:FF"] == 26


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_morning_uses_the_quiet_level_for_the_phone_speaker(tmp_path: Path) -> None:
    _install_fake_volume(tmp_path, [])

    result = _run(tmp_path, "morning")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 5"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_morning_uses_the_connected_device_level(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")
    _install_fake_volume(tmp_path, [])

    result = _run(tmp_path, "morning")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 26"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_applies_the_level_without_muting_when_route_is_already_bluetooth(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["26", "26"])
    _install_fake_dumpsys(tmp_path, ["bluetooth"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 26"]
    assert _notification_volume_log(tmp_path) == ["notification 15"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["speaker"] == 18


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_does_not_reapply_the_level_after_the_initial_set(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["17", "26", "26"])
    _install_fake_dumpsys(tmp_path, ["bluetooth"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 26"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_sets_notification_to_three_quarters_of_music(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "17")
    _install_fake_volume(tmp_path, ["15", "17"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _notification_volume_log(tmp_path) == ["notification 13"]


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_waits_for_the_bluetooth_route_before_restoring_volume(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["17"])
    _install_fake_dumpsys(
        tmp_path, ["local", "local", "local", "local", "local", "local", "bluetooth"]
    )

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["speaker"] == 18


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_waits_for_the_speaker_route_before_restoring_volume(
    tmp_path: Path,
) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(
        json.dumps(
            {
                "AA:BB:CC:DD:EE:FF": 26,
                "connected": "AA:BB:CC:DD:EE:FF",
                "phase": "connected",
                "speaker": 18,
            }
        )
    )
    _install_fake_volume(tmp_path, ["22"])
    _install_fake_dumpsys(tmp_path, ["bluetooth", "bluetooth", "bluetooth", "local"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 18"]
    state_data = json.loads(state.read_text())
    assert state_data["AA:BB:CC:DD:EE:FF"] == 22


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_after_the_route_switched_does_not_save_the_speaker_level(
    tmp_path: Path,
) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(
        json.dumps(
            {
                "AA:BB:CC:DD:EE:FF": 26,
                "connected": "AA:BB:CC:DD:EE:FF",
                "phase": "connected",
                "speaker": 18,
            }
        )
    )
    _install_fake_volume(tmp_path, ["15"])
    _install_fake_dumpsys(tmp_path, ["local"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 18"]
    state_data = json.loads(state.read_text())
    assert state_data["AA:BB:CC:DD:EE:FF"] == 26


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_falls_back_to_termux_audio_info_when_dumpsys_is_missing(
    tmp_path: Path,
) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"AA:BB:CC:DD:EE:FF": 26, "speaker": 15}))
    _install_fake_volume(tmp_path, ["17", "26", "26"])
    _install_fake_audio_info(tmp_path, ["bluetooth"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 26"]
    state_data = json.loads(state.read_text())
    assert state_data["speaker"] == 15


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_connect_uses_audio_info_to_wait_for_the_bluetooth_route(
    tmp_path: Path,
) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26", "26"])
    _install_fake_audio_info(tmp_path, ["local", "local", "local", "bluetooth"])

    result = _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 0", "music 26"]
    state = json.loads((tmp_path / "tasker" / "bt-volume.json").read_text())
    assert state["speaker"] == 18


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_disconnect_uses_audio_info_to_wait_for_the_speaker_route(
    tmp_path: Path,
) -> None:
    state = tmp_path / "tasker" / "bt-volume.json"
    state.parent.mkdir(parents=True)
    state.write_text(
        json.dumps(
            {
                "AA:BB:CC:DD:EE:FF": 26,
                "connected": "AA:BB:CC:DD:EE:FF",
                "phase": "connected",
                "speaker": 18,
            }
        )
    )
    _install_fake_volume(tmp_path, ["22"])
    _install_fake_audio_info(tmp_path, ["bluetooth", "bluetooth", "bluetooth", "local"])

    result = _run(tmp_path, "disconnect", "AA:BB:CC:DD:EE:FF")

    assert result.returncode == 0
    assert _volume_log(tmp_path) == ["music 18"]
    state_data = json.loads(state.read_text())
    assert state_data["AA:BB:CC:DD:EE:FF"] == 22


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_list_hides_the_saved_speaker_and_connection_state(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")
    _install_fake_volume(tmp_path, ["18", "26"])
    _run(tmp_path, "connect", "AA:BB:CC:DD:EE:FF")

    result = _run(tmp_path, "list")

    assert json.loads(result.stdout) == {"AA:BB:CC:DD:EE:FF": 26}
