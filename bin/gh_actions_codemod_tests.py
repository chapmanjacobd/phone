#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""Tests for gh.actions.codemod."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("gh.actions.codemod")
_LOADER = importlib.machinery.SourceFileLoader("gh_actions_codemod", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("gh_actions_codemod", _LOADER)
assert _SPEC is not None
codemod = importlib.util.module_from_spec(_SPEC)
sys.modules["gh_actions_codemod"] = codemod
_LOADER.exec_module(codemod)


RELEASE_WORKFLOW = """\
name: release
on:
  push:
    tags: ["v*"]
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Create release
        uses: softprops/action-gh-release@v2
        with:
          tag_name: ${{ github.ref_name }}
          name: Release ${{ github.ref_name }}
          draft: false
          generate_release_notes: true
          files: |
            dist/*.tar.gz
            dist/*.zip
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
"""

RELEASE_WORKFLOW_REWRITTEN = """\
name: release
on:
  push:
    tags: ["v*"]
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Create release
        run: |
          gh release create "$GHA_RELEASE_TAG" --title "$GHA_RELEASE_TITLE" --generate-notes dist/*.tar.gz dist/*.zip
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          GHA_RELEASE_TAG: ${{ github.ref_name }}
          GHA_RELEASE_TITLE: Release ${{ github.ref_name }}
"""


def test_rewrites_expression_values_through_the_environment() -> None:
    result = codemod.rewrite(RELEASE_WORKFLOW, "release.yml")
    assert result.text == RELEASE_WORKFLOW_REWRITTEN
    assert result.warnings == []


def test_rewrites_literal_values_and_adds_the_default_token() -> None:
    original = """\
name: a
on: push
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: softprops/action-gh-release@v2
        with:
          tag_name: v1.2.3
          name: My Release
          body: |
            line one
            line two
          draft: true
"""
    expected = """\
name: a
on: push
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - run: |
          gh release create v1.2.3 --title 'My Release' --notes "$GHA_RELEASE_BODY" --draft
        env:
          GHA_RELEASE_BODY: |
            line one
            line two
          GH_TOKEN: ${{ github.token }}
"""
    result = codemod.rewrite(original, "a.yml")
    assert result.text == expected
    assert result.warnings == []


def test_skips_inputs_it_cannot_map() -> None:
    original = """\
name: b
on: push
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: softprops/action-gh-release@v2
        with:
          tag_name: v1
          fail_on_unmatched_files: true
"""
    result = codemod.rewrite(original, "b.yml")
    assert result.text == original
    assert len(result.warnings) == 1
    assert "fail_on_unmatched_files" in result.warnings[0]
    assert "b.yml:7" in result.warnings[0]


def test_leaves_workflows_without_the_action_alone() -> None:
    original = """\
name: ci
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test
"""
    result = codemod.rewrite(original, "ci.yml")
    assert result.text == original
    assert result.warnings == []


def test_is_idempotent() -> None:
    once = codemod.rewrite(RELEASE_WORKFLOW, "release.yml").text
    twice = codemod.rewrite(once, "release.yml").text
    assert twice == once


def test_cli_dry_run_reports_changes_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workflow = tmp_path / "release.yml"
    workflow.write_text(RELEASE_WORKFLOW)

    assert codemod.main([str(workflow)]) == 1

    assert workflow.read_text() == RELEASE_WORKFLOW
    assert "-        uses: softprops/action-gh-release@v2" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--write", "--fix"])
def test_cli_write_updates_the_file(tmp_path: Path, flag: str) -> None:
    workflow = tmp_path / "release.yml"
    workflow.write_text(RELEASE_WORKFLOW)

    assert codemod.main([flag, str(workflow)]) == 0

    assert workflow.read_text() == RELEASE_WORKFLOW_REWRITTEN
    assert codemod.main([str(workflow)]) == 0
