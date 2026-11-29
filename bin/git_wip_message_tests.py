#!/usr/bin/env pytest
"""Tests for git-wip-message."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_SCRIPT = Path(__file__).with_name("git-wip-message")
_LOADER = importlib.machinery.SourceFileLoader("git_wip_message", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_wip_message", _LOADER)
assert _SPEC is not None
wip = importlib.util.module_from_spec(_SPEC)
sys.modules["git_wip_message"] = wip
_LOADER.exec_module(wip)


def staged_args(**overrides):
    """Return arguments for a staged diff, with overrides."""
    values = {"staged": True, "commit_hash": "HEAD"}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_track_moved_pure_moves() -> None:
    """Identical added and removed lines are reported as moves."""
    added, removed, modified, moved = wip.track_moved(
        ["same line", "another"], ["same line", "another"]
    )
    assert (added, removed, modified) == ([], [], [])
    assert moved == ["same line", "another"]


def test_track_moved_near_identical_edits() -> None:
    """A close replacement is a modification, not an add and a delete."""
    added, removed, modified, moved = wip.track_moved(["hello world"], ["hello worlds"])
    assert (added, removed, moved) == ([], [], [])
    assert modified == ["hello world"]


def test_track_moved_unrelated_lines() -> None:
    """Unrelated lines stay added and removed."""
    added, removed, modified, moved = wip.track_moved(
        ["completely new"], ["unrelated old"]
    )
    assert added == ["completely new"]
    assert removed == ["unrelated old"]
    assert (modified, moved) == ([], [])


def test_track_moved_keeps_duplicate_occurrences() -> None:
    """Only a matching occurrence is moved, leaving the duplicate behind."""
    added, removed, modified, moved = wip.track_moved(["x", "x"], ["x"])
    assert added == ["x"]
    assert removed == []
    assert moved == ["x"]
    assert modified == []


def test_get_diff_parses_staged_name_status(git_repo) -> None:
    """Name-status output is grouped by status, including renames."""
    repo = git_repo
    repo.commit_file("kept.txt", "kept\n", "base kept")
    repo.commit_file("gone.txt", "gone\n", "base gone")
    repo.commit_file("old.txt", "old\n", "base old")
    repo.file("kept.txt").write_text("changed\n")
    repo.file("gone.txt").unlink()
    repo.run_git("mv", "old.txt", "new.txt")
    repo.file("added.txt").write_text("added\n")
    repo.run_git("add", "-A")

    diff = wip.get_diff(staged_args())

    assert dict(diff) == {
        "M": ["kept.txt"],
        "D": ["gone.txt"],
        "R100": ["old.txt -> new.txt"],
        "A": ["added.txt"],
    }


def test_get_diff_parses_a_committed_diff(git_repo) -> None:
    """The commit-hash mode uses the same parser."""
    repo = git_repo
    repo.commit_file("kept.txt", "kept\n", "base kept")
    repo.commit_file("gone.txt", "gone\n", "base gone")
    repo.commit_file("old.txt", "old\n", "base old")
    repo.file("kept.txt").write_text("changed\n")
    repo.file("gone.txt").unlink()
    repo.run_git("mv", "old.txt", "new.txt")
    repo.file("added.txt").write_text("added\n")
    repo.run_git("add", "-A")
    repo.run_git("commit", "-m", "target")

    diff = wip.get_diff(staged_args(staged=False, commit_hash="HEAD"))

    assert dict(diff) == {
        "M": ["kept.txt"],
        "D": ["gone.txt"],
        "R100": ["old.txt -> new.txt"],
        "A": ["added.txt"],
    }


def test_get_diff_with_no_changes(git_repo) -> None:
    """An empty diff produces an empty mapping."""
    repo = git_repo
    repo.commit_file("file.txt", "content\n", "base")
    assert dict(wip.get_diff(staged_args())) == {}


def test_get_diff_exits_on_git_failure() -> None:
    """A failed git diff exits with status 1."""
    with pytest.raises(SystemExit) as excinfo:
        wip.get_diff(staged_args(staged=False, commit_hash="does-not-exist"))
    assert excinfo.value.code == 1


def test_get_diff_stats_normal(git_repo) -> None:
    """Normal numstat output becomes added/deleted counts."""
    repo = git_repo
    repo.commit_file("file.txt", "one\ntwo\nthree\n", "base")
    repo.file("file.txt").write_text("one\nTWO\nthree\nfour\n")
    repo.run_git("add", "file.txt")

    assert wip.get_diff_stats(staged_args(), "file.txt") == {
        "added": 2,
        "deleted": 1,
    }


def test_get_diff_stats_binary(git_repo) -> None:
    """Binary numstat has no numeric counts."""
    repo = git_repo
    repo.commit_file("data.bin", b"\0base\n", "base")
    repo.file("data.bin").write_bytes(b"\0changed\n")
    repo.run_git("add", "data.bin")

    assert wip.get_diff_stats(staged_args(), "data.bin") == {}


def test_get_diff_stats_failure() -> None:
    """A failed git command returns an empty mapping."""
    assert (
        wip.get_diff_stats(
            staged_args(staged=False, commit_hash="does-not-exist"), "file.txt"
        )
        == {}
    )


def test_get_diff_line_added_and_deleted(git_repo) -> None:
    """Added and deleted lines are described textually."""
    repo = git_repo
    repo.commit_file("file.txt", "alpha\nbeta\ngamma\n", "base")
    repo.file("file.txt").write_text("alpha\nBETA changed\ngamma\ndelta\n")
    repo.run_git("add", "file.txt")

    assert wip.get_diff_line(staged_args(), "file.txt") == (
        "Added text 'BETA changed⏎delta'; Deleted text 'beta'"
    )


def test_get_diff_line_moved(git_repo) -> None:
    """A line removed in one place and added in another is a move."""
    repo = git_repo
    base = "one\n" + "".join(f"line {number}\n" for number in range(2, 20))
    repo.commit_file("file.txt", base, "base")
    repo.file("file.txt").write_text(
        "".join(f"line {number}\n" for number in range(2, 20)) + "one\n"
    )
    repo.run_git("add", "file.txt")

    assert wip.get_diff_line(staged_args(), "file.txt") == "Moved text 'one'"


def test_get_diff_line_modified(git_repo) -> None:
    """A near-identical replacement is described as a modification."""
    repo = git_repo
    repo.commit_file("file.txt", "hello world\n", "base")
    repo.file("file.txt").write_text("hello worlds\n")
    repo.run_git("add", "file.txt")

    assert wip.get_diff_line(staged_args(), "file.txt") == (
        "Modified text to 'hello worlds'"
    )


def test_get_diff_line_failure() -> None:
    """A failed git command returns None."""
    assert (
        wip.get_diff_line(
            staged_args(staged=False, commit_hash="does-not-exist"), "file.txt"
        )
        is None
    )


@pytest.mark.parametrize(
    ("diff_line", "stats", "filename", "expected"),
    [
        ("short", {}, "dir/file.txt", "file.txt: short"),
        (
            "x" * 130,
            {"added": 3, "deleted": 1},
            "dir/file.txt",
            "file.txt: 3 lines added, 1 lines deleted",
        ),
        ("x" * 130, {"added": 2}, "file.txt", "file.txt: 2 lines added"),
        ("x" * 130, {"deleted": 4}, "file.txt", "file.txt: 4 lines deleted"),
        (None, {}, "old.txt -> new.txt", "Renamed old.txt -> new.txt"),
        (None, {}, "plain.txt", "plain.txt"),
    ],
)
def test_format_single_file_message(
    monkeypatch, diff_line, stats, filename, expected
) -> None:
    """Single-file messages prefer a short diff line, then stats, then the name."""
    monkeypatch.setattr(wip, "get_diff_line", lambda args, path: diff_line)
    monkeypatch.setattr(wip, "get_diff_stats", lambda args, path: stats)
    assert wip.format_single_file_message(staged_args(), filename) == expected


def test_format_files_for_message_groups_large_folders() -> None:
    """Up to three names are listed; larger folders are summarized."""
    assert wip.format_files_for_message([]) == ""
    assert wip.format_files_for_message(["a/x.py", "a/y.py", "a/z.py"]) == (
        "x.py, y.py, z.py"
    )
    assert (
        wip.format_files_for_message(["a/1.py", "a/2.py", "a/3.py", "a/4.py"])
        == "4 files in a"
    )
    assert wip.format_files_for_message(["a/x.py", "b/y.py"]) == "x.py, y.py"
    assert wip.format_files_for_message(["1.py", "2.py", "3.py", "4.py"]) == (
        "4 files in ."
    )


def test_build_commit_message_covers_all_statuses(monkeypatch) -> None:
    """Added, modified, deleted, and renamed groups are all described."""
    mapping = {
        "A": ["x.py", "y.py"],
        "M": ["m.py"],
        "D": ["d.py"],
        "R100": ["old.py -> new.py"],
    }
    monkeypatch.setattr(wip, "get_diff", lambda args: mapping)

    assert wip.build_commit_message(staged_args()) == (
        "Added x.py, y.py; Modified m.py; Deleted d.py; Renamed old.py -> new.py"
    )


def test_build_commit_message_single_file(monkeypatch) -> None:
    """One changed file is delegated to the single-file formatter."""
    monkeypatch.setattr(wip, "get_diff", lambda args: {"M": ["only.py"]})
    called = []

    def single(args, filename):
        called.append(filename)
        return "sentinel"

    monkeypatch.setattr(wip, "format_single_file_message", single)
    assert wip.build_commit_message(staged_args()) == "sentinel"
    assert called == ["only.py"]


def test_build_commit_message_empty(monkeypatch) -> None:
    """No changes produce no message."""
    monkeypatch.setattr(wip, "get_diff", lambda args: {})
    assert wip.build_commit_message(staged_args()) == ""


def test_main_staged(git_repo, monkeypatch, capsys) -> None:
    """The command prints a message for staged changes."""
    repo = git_repo
    repo.commit_file("file.txt", "alpha\nbeta\n", "base")
    repo.file("file.txt").write_text("alpha\nBETA changed\n")
    repo.run_git("add", "file.txt")

    monkeypatch.setattr(sys, "argv", ["git-wip-message", "--staged"])
    wip.main()

    out = capsys.readouterr().out
    assert "file.txt:" in out
    assert "BETA changed" in out
