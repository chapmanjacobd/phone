#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the duplicate-folder merge helpers."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("library.utils")
_HERE = Path(__file__).parent


def _load(name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(_HERE / f"{name}.py"))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture(params=("folders.merge.common", "folders.mv.merge.common"))
def merge_module(request: pytest.FixtureRequest):
    return _load(request.param)


def test_existing_destination_files_are_not_overwritten(
    merge_module, tmp_path: Path
) -> None:
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    (src / "same.txt").write_text("source", encoding="utf-8")
    (dest / "same.txt").write_text("destination", encoding="utf-8")

    assert merge_module.merge_folders(str(src), str(dest)) == 0
    assert (dest / "same.txt").read_text(encoding="utf-8") == "destination"
    assert (src / "same.txt").read_text(encoding="utf-8") == "source"


def test_replace_moves_the_source_file(merge_module, tmp_path: Path) -> None:
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    (src / "same.txt").write_text("source", encoding="utf-8")
    (dest / "same.txt").write_text("destination", encoding="utf-8")

    assert merge_module.merge_folders(str(src), str(dest), replace=True) == 1
    assert (dest / "same.txt").read_text(encoding="utf-8") == "source"
    assert not (src / "same.txt").exists()
