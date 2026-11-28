#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the Appium restore helper."""

from __future__ import annotations

import importlib.machinery
import importlib.util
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
