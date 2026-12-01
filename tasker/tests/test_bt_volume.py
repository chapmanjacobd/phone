#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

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


def _run(
    tmp_path: Path,
    *arguments: str,
    hour: str = "12",
) -> subprocess.CompletedProcess[str]:
    """Run ``bt.volume`` with an isolated state directory."""
    assert _FISH is not None
    environment = os.environ | {
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path),
        "BT_VOLUME_HOUR": hour,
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
def test_quiet_hours_cap_restored_volume(tmp_path: Path) -> None:
    _run(tmp_path, "set", "AA:BB:CC:DD:EE:FF", "26")

    result = _run(tmp_path, "get", "AA:BB:CC:DD:EE:FF", hour="23")

    assert result.stdout.strip() == "5"


@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_speaker_volume_follows_quiet_hours(tmp_path: Path) -> None:
    assert _run(tmp_path, "speaker", hour="12").stdout.strip() == "12"
    assert _run(tmp_path, "speaker", hour="23").stdout.strip() == "5"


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
