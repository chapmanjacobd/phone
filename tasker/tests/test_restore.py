#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the rish-driven Tasker restore helper."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parents[1] / "restore.py"
_LOADER = importlib.machinery.SourceFileLoader("tasker_restore", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("tasker_restore", _LOADER)
assert _SPEC is not None
rs = importlib.util.module_from_spec(_SPEC)
sys.modules["tasker_restore"] = rs
_LOADER.exec_module(rs)


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(rs)
    assert failures == 0


def test_parse_bounds() -> None:
    assert rs.parse_bounds("[0,0][100,50]") == (0, 0, 100, 50)


def test_parse_bounds_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="invalid bounds"):
        rs.parse_bounds("not bounds")


def test_node_center() -> None:
    node = rs.UiNode(text="OK", desc="", resource_id="", bounds=(10, 20, 30, 60))

    assert node.center == (20, 40)


def test_load_nodes_skips_nodes_without_bounds(tmp_path: Path) -> None:
    path = tmp_path / "window.xml"
    path.write_text(
        """<hierarchy>
  <node text="OK" resource-id="pkg:id/button1" bounds="[10,20][30,40]" />
  <node text="No bounds" />
  <node text="Bad bounds" bounds="bad" />
</hierarchy>""",
        encoding="utf-8",
    )

    nodes = rs.load_nodes(path)

    assert len(nodes) == 1
    assert nodes[0].text == "OK"
    assert nodes[0].resource_id == "pkg:id/button1"


def test_find_node_matches_text_desc_and_resource_id() -> None:
    nodes = [
        rs.UiNode("Data", "", "pkg:id/title", (0, 0, 10, 10)),
        rs.UiNode("", "More options", "pkg:id/more", (20, 0, 30, 10)),
        rs.UiNode("", "", "pkg:id/edittext", (0, 20, 10, 30)),
    ]

    assert rs.find_node(nodes, text="Data") is nodes[0]
    assert rs.find_node(nodes, desc="More options") is nodes[1]
    assert rs.find_node(nodes, resource_id_suffix="edittext") is nodes[2]
    assert rs.find_node(nodes, text="Missing") is None


def test_find_node_can_match_substrings() -> None:
    nodes = [rs.UiNode("This will overwrite existing data.", "", "", (0, 0, 1, 1))]

    assert rs.find_node(nodes, text="overwrite", contains=True) is nodes[0]
    assert rs.find_node(nodes, text="overwrite") is None


def test_prepare_backup_copies_valid_backup(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    source.write_text("<TaskerData></TaskerData>", encoding="utf-8")
    destination = tmp_path / "tasker-restore.xml"

    assert rs.prepare_backup(source, destination) == destination
    assert destination.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")


def test_prepare_backup_rejects_unrendered_tokens(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    source.write_text("<TaskerData>{{UUID_1}}</TaskerData>", encoding="utf-8")

    with pytest.raises(SystemExit, match="secret tokens"):
        rs.prepare_backup(source, tmp_path / "out.xml")


def test_prepare_backup_rejects_non_backup(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    source.write_text("<NotTasker />", encoding="utf-8")

    with pytest.raises(SystemExit, match="not a full Tasker data backup"):
        rs.prepare_backup(source, tmp_path / "out.xml")


def test_build_parser_accepts_backup_and_dry_run() -> None:
    args = rs.build_parser().parse_args(["backup.xml", "--dry-run", "--keep-backup"])

    assert args.backup == Path("backup.xml")
    assert args.dry_run is True
    assert args.keep_backup is True
