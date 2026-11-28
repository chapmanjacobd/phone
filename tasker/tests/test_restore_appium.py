#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the Appium restore helper."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parents[1] / "restore_appium.py"
_LOADER = importlib.machinery.SourceFileLoader("tasker_restore_appium", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("tasker_restore_appium", _LOADER)
assert _SPEC is not None
ra = importlib.util.module_from_spec(_SPEC)
sys.modules["tasker_restore_appium"] = ra
_LOADER.exec_module(ra)


def test_parse_adb_devices() -> None:
    output = (
        "List of devices attached\n"
        "abc123\tdevice\n"
        "offline1\toffline\n"
        "unauth1\tunauthorized\n"
        "def456\tdevice product:foo model:bar\n"
    )

    assert ra.parse_adb_devices(output) == ["abc123", "def456"]
    assert ra.parse_adb_devices("") == []


def test_xpath_text_is_quoted_correctly() -> None:
    assert ra.xpath_text("Data") == "//*[@text='Data']"
    assert ra.xpath_text("Data", contains=True) == "//*[contains(@text, 'Data')]"
    assert ra.xpath_text("it's") == '//*[@text="it\'s"]'


def test_prepare_backup_accepts_a_full_backup(tmp_path: Path) -> None:
    source = tmp_path / "backup.xml"
    source.write_text("<TaskerData></TaskerData>", encoding="utf-8")

    local, cleanup = ra.prepare_backup(source)

    assert local == source.resolve()
    assert cleanup is False


def test_prepare_backup_rejects_unrendered_tokens(tmp_path: Path) -> None:
    source = tmp_path / "backup.xml"
    source.write_text("<TaskerData>{{UUID_1}}</TaskerData>", encoding="utf-8")

    with pytest.raises(SystemExit, match="secret tokens"):
        ra.prepare_backup(source)


def test_prepare_backup_rejects_non_backup(tmp_path: Path) -> None:
    source = tmp_path / "backup.xml"
    source.write_text("<NotTasker />", encoding="utf-8")

    with pytest.raises(SystemExit, match="not a full Tasker data backup"):
        ra.prepare_backup(source)


def test_uninstall_appium_uses_adb_for_installed_packages(monkeypatch) -> None:
    installed = set(ra.APPIUM_PACKAGES)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[3:5] == ["shell", "pm"]:
            output = "".join(f"package:{package}\n" for package in installed)
            return subprocess.CompletedProcess(command, 0, output, "")
        installed.remove(command[-1])
        return subprocess.CompletedProcess(command, 0, "Success\n", "")

    monkeypatch.setattr(ra, "run", fake_run)

    assert ra.uninstall_appium("abc") == set()
    uninstall_calls = [command for command in calls if "uninstall" in command]
    assert [command[-1] for command in uninstall_calls] == list(ra.APPIUM_PACKAGES)
    assert all(command[:4] == ["adb", "-s", "abc", "uninstall"] for command in uninstall_calls)


def test_uninstall_appium_reports_packages_that_remain(monkeypatch) -> None:
    def fake_run(command: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        if command[3:5] == ["shell", "pm"]:
            return subprocess.CompletedProcess(
                command, 0, "package:io.appium.settings\n", ""
            )
        return subprocess.CompletedProcess(
            command, 1, "Failure [DELETE_FAILED_INTERNAL_ERROR]\n", ""
        )

    monkeypatch.setattr(ra, "run", fake_run)

    assert ra.uninstall_appium("abc") == {"io.appium.settings"}


def test_main_uninstall_does_not_prepare_a_backup(monkeypatch) -> None:
    monkeypatch.setattr(ra, "check_adb", lambda: None)
    monkeypatch.setattr(ra, "select_device", lambda udid: "abc")
    monkeypatch.setattr(ra, "uninstall_appium", lambda udid: set())

    def fail_prepare_backup(source):
        raise AssertionError("a backup should not be prepared for --uninstall")

    monkeypatch.setattr(ra, "prepare_backup", fail_prepare_backup)

    assert ra.main(["--uninstall"]) == 0


def test_main_uninstall_fails_when_a_package_remains(monkeypatch) -> None:
    monkeypatch.setattr(ra, "check_adb", lambda: None)
    monkeypatch.setattr(ra, "select_device", lambda udid: "abc")
    monkeypatch.setattr(ra, "uninstall_appium", lambda udid: {"io.appium.settings"})

    with pytest.raises(SystemExit, match="io.appium.settings"):
        ra.main(["--uninstall"])


def test_build_parser_accepts_appium_options() -> None:
    args = ra.build_parser().parse_args(
        [
            "backup.xml",
            "--udid",
            "abc",
            "--appium-url",
            "http://127.0.0.1:4723",
            "--cleanup",
            "uninstall",
        ]
    )

    assert args.backup == Path("backup.xml")
    assert args.udid == "abc"
    assert args.appium_url == "http://127.0.0.1:4723"
    assert args.cleanup == "uninstall"
