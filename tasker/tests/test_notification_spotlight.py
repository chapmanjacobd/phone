#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for the Notification spotlight UI automation helper."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from _support import load_script

ns = load_script("notification_spotlight", "notification_spotlight.py")


def test_parse_adb_devices_keeps_only_connected_devices() -> None:
    text = (
        "List of devices attached\n"
        "192.168.1.15:38063\tdevice product:dash model:2602BPC18G\n"
        "adb-EXAMPLE._adb-tls-connect._tcp\tdevice\n"
        "offline-device\toffline\n"
        "unauthorized-device\tunauthorized\n"
    )

    assert ns.parse_adb_devices(text) == [
        "192.168.1.15:38063",
        "adb-EXAMPLE._adb-tls-connect._tcp",
    ]


def _fake_run_factory(output: str, returncode: int = 0):
    def fake_run(command: list[str], *, check: bool = True, timeout: float = 120):
        return subprocess.CompletedProcess(
            command, returncode, stdout=output, stderr=""
        )

    return fake_run


def test_select_device_prefers_tcp_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    devices = (
        "List of devices attached\n"
        "adb-EXAMPLE._adb-tls-connect._tcp\tdevice\n"
        "192.168.1.15:38063\tdevice\n"
    )
    monkeypatch.setattr(ns, "run", _fake_run_factory(devices))

    assert ns.select_device(None) == "192.168.1.15:38063"


def test_select_device_honours_explicit_udid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ns,
        "run",
        _fake_run_factory("List of devices attached\n"),
    )

    assert ns.select_device("serial-1") == "serial-1"


def test_select_device_rejects_no_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ns,
        "run",
        _fake_run_factory("List of devices attached\n"),
    )

    with pytest.raises(SystemExit, match="no adb device"):
        ns.select_device(None)


def test_third_party_packages_reads_package_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = (
        "package:com.example.b\n"
        "package:com.example.a\n"
        "package:com.example.system\n"
    )
    monkeypatch.setattr(ns, "run", _fake_run_factory(output))

    assert ns.third_party_packages("serial-1") == [
        "com.example.a",
        "com.example.b",
        "com.example.system",
    ]


def test_third_party_packages_reports_listing_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ns,
        "run",
        _fake_run_factory("failure\n", returncode=1),
    )

    with pytest.raises(SystemExit, match="could not list packages"):
        ns.third_party_packages("serial-1")


def test_build_parser_defaults() -> None:
    args = ns.build_parser().parse_args([])

    assert args.packages == []
    assert args.limit == 0
    assert args.dry_run is False
    assert args.verbose == 0


def test_build_parser_targets_packages() -> None:
    args = ns.build_parser().parse_args(
        ["--dry-run", "-vv", "--limit", "3", "com.whatsapp", "com.example"]
    )

    assert args.packages == ["com.whatsapp", "com.example"]
    assert args.dry_run is True
    assert args.verbose == 2
    assert args.limit == 3


def test_script_file_is_executable() -> None:
    path = Path(__file__).parents[1] / "notification_spotlight.py"

    assert path.stat().st_mode & 0o111
