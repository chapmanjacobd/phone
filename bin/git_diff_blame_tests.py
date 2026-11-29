#!/usr/bin/env pytest
"""Tests for git-diff-blame."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("git-diff-blame")
_LOADER = importlib.machinery.SourceFileLoader("git_diff_blame", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_diff_blame", _LOADER)
assert _SPEC is not None
gdb = importlib.util.module_from_spec(_SPEC)
sys.modules["git_diff_blame"] = gdb
_LOADER.exec_module(gdb)


@pytest.mark.parametrize(
    ("line", "counts"),
    [
        ("@@ -1 +1 @@", (None, None)),
        ("@@ -10,0 +20,3 @@", ("0", "3")),
        ("@@ -1,2 +3,4 @@ function", ("2", "4")),
        ("@@ -0,0 +1 @@", ("0", None)),
    ],
)
def test_hunk_re_parses_counts(line: str, counts) -> None:
    """Omitted and explicit hunk counts are both understood."""
    match = gdb.HUNK_RE.match(line)
    assert match is not None
    assert match.group("old_count") == counts[0]
    assert match.group("new_count") == counts[1]


@pytest.mark.parametrize(
    "line",
    [
        "not a hunk",
        "@@ -1 +1",
        "@@ -a +b @@",
        " @@ -1 +1 @@",
        "@@ 1 +1 @@",
    ],
)
def test_hunk_re_rejects_malformed_hunks(line: str) -> None:
    """Malformed hunk headers do not match."""
    assert gdb.HUNK_RE.match(line) is None


@pytest.mark.parametrize(
    ("revision", "contents", "porcelain", "expected"),
    [
        (None, None, True, ["blame", "--line-porcelain", "--", "file.txt"]),
        ("HEAD", None, True, ["blame", "--line-porcelain", "HEAD", "--", "file.txt"]),
        (
            None,
            "/tmp/contents",
            True,
            [
                "blame",
                "--line-porcelain",
                "--contents",
                "/tmp/contents",
                "--",
                "file.txt",
            ],
        ),
        (
            "HEAD",
            "/tmp/contents",
            False,
            ["blame", "--contents", "/tmp/contents", "HEAD", "--", "file.txt"],
        ),
    ],
)
def test_blame_arguments(revision, contents, porcelain, expected) -> None:
    """Revision, contents, and porcelain options are ordered predictably."""
    assert gdb.blame_arguments(revision, "file.txt", contents, porcelain) == expected


def test_blame_lines_from_a_repository(git_repo, tmp_path: Path) -> None:
    """Porcelain output maps final line numbers to metadata and content."""
    repo = git_repo
    sha = repo.commit_file("file.txt", "alpha\nbeta\n", "base")

    blamed = gdb.blame_lines("HEAD", "file.txt")

    expected = f"[{sha[:9]} Test User]"
    assert blamed[1] == (expected, "alpha")
    assert blamed[2] == (expected, "beta")

    contents = tmp_path / "contents.txt"
    contents.write_text("alpha changed\nbeta\n")
    changed = gdb.blame_lines("HEAD", "file.txt", str(contents))
    assert changed[1][1] == "alpha changed"
    assert changed[2][1] == "beta"


def test_blame_lines_returns_empty_on_git_failure(git_repo) -> None:
    """A failed git blame returns an empty mapping."""
    git_repo.commit_file("file.txt", "alpha\n", "base")
    assert gdb.blame_lines("does-not-exist", "file.txt") == {}
    assert gdb.blame_lines("HEAD", "missing.txt") == {}


def test_blame_lines_ignores_malformed_porcelain(monkeypatch) -> None:
    """Short headers and non-numeric line numbers are skipped."""
    output = (
        "abc123456789 1 2 1\n"
        "author Alice\n"
        "\tsecond line\n"
        "def4567890 2 not-a-number 1\n"
        "\tignored\n"
        "aaa111111111 3 3 1\n"
        "author Bob\n"
        "\tthird line\n"
    )

    def fake_run(arguments):
        return subprocess.CompletedProcess(arguments, 0, output, "")

    monkeypatch.setattr(gdb, "run_git", fake_run)
    blamed = gdb.blame_lines("HEAD", "file.txt")
    assert blamed == {
        2: ("[abc123456 Alice]", "second line"),
        3: ("[aaa111111 Bob]", "third line"),
    }


def test_blame_lines_returns_empty_for_failed_process(monkeypatch) -> None:
    """A non-zero git result is treated as missing blame data."""

    def fake_run(arguments):
        return subprocess.CompletedProcess(arguments, 128, "", "fatal")

    monkeypatch.setattr(gdb, "run_git", fake_run)
    assert gdb.blame_lines("HEAD", "file.txt") == {}


def test_metadata_falls_back_for_unknown_lines() -> None:
    """Known lines use their metadata and unknown lines say so."""
    blamed = {1: ("[abcdef123 Alice]", "line")}
    assert gdb.metadata(blamed, 1) == "[abcdef123 Alice]"
    assert gdb.metadata(blamed, 2) == "[unknown]"


def test_render_diff_numbers_old_and_new_lines(capsys) -> None:
    """Removed lines use old numbers and added lines use new numbers."""
    diff = (
        "diff --git a/file.txt b/file.txt\n"
        "--- a/file.txt\n"
        "+++ b/file.txt\n"
        "@@ -1,2 +1,2 @@\n"
        " context\n"
        "-old\n"
        "+new\n"
        "\\ No newline at end of file\n"
        "ignored tail\n"
    )
    base = {
        1: ("[old111111 Alice]", "context"),
        2: ("[old222222 Alice]", "old"),
    }
    current = {
        1: ("[new111111 Bob]", "context"),
        2: ("[new222222 Bob]", "new"),
    }

    assert gdb.render_diff(diff, base, current) is True

    lines = capsys.readouterr().out.splitlines()
    assert "diff --git a/file.txt b/file.txt" in lines
    assert " [new111111 Bob] context" in lines
    assert "-[old222222 Alice] old" in lines
    assert "+[new222222 Bob] new" in lines
    assert "\\ No newline at end of file" in lines
    assert "ignored tail" not in lines


def test_render_diff_without_hunks_returns_false(capsys) -> None:
    """A diff with no hunks is not rendered."""
    assert gdb.render_diff("Binary files a/x and b/x differ\n", {}, {}) is False
    assert "Binary files a/x and b/x differ" in capsys.readouterr().out


def test_render_diff_with_omitted_counts(capsys) -> None:
    """Hunks without counts still advance the line numbers."""
    diff = "@@ -5 +8 @@\n-old\n+new\n"
    base = {5: ("[base]", "old")}
    current = {8: ("[current]", "new")}
    assert gdb.render_diff(diff, base, current) is True
    out = capsys.readouterr().out.splitlines()
    assert "-[base] old" in out
    assert "+[current] new" in out


def test_changed_paths_staged_and_unstaged(git_repo) -> None:
    """Changed paths are listed for the working tree and the index."""
    repo = git_repo
    repo.commit_file("a.txt", "a\n", "a")
    repo.commit_file("b.txt", "b\n", "b")
    assert gdb.changed_paths("HEAD", staged=False) == []
    assert gdb.changed_paths("HEAD", staged=True) == []

    repo.file("a.txt").write_text("a changed\n")
    repo.file("b.txt").write_text("b changed\n")
    repo.run_git("add", "b.txt")

    assert gdb.changed_paths("HEAD", staged=False) == ["a.txt", "b.txt"]
    assert gdb.changed_paths("HEAD", staged=True) == ["b.txt"]


def test_changed_paths_failure_returns_none(git_repo, capsys) -> None:
    """An unresolvable revision is reported and returns None."""
    assert gdb.changed_paths("does-not-exist", staged=False) is None
    assert capsys.readouterr().err


def test_is_revision_and_is_tracked_path(git_repo) -> None:
    """Revisions and tracked paths are distinguished from random strings."""
    repo = git_repo
    sha = repo.commit_file("tracked.txt", "tracked\n", "base")
    repo.run_git("checkout", "-q", "-b", "empty")
    assert gdb.is_revision("HEAD")
    assert gdb.is_revision(sha)
    assert gdb.is_revision("main")
    assert not gdb.is_revision("tracked.txt")
    assert not gdb.is_revision("not-a-ref")

    assert gdb.is_tracked_path("tracked.txt")
    repo.file("untracked.txt").write_text("untracked\n")
    assert gdb.is_tracked_path("untracked.txt")
    assert not gdb.is_tracked_path("missing.txt")

    repo.file("tracked.txt").unlink()
    assert gdb.is_tracked_path("tracked.txt")


def test_render_path_unstaged_diff(git_repo, capsys) -> None:
    """An unstaged hunk shows old and new line metadata."""
    repo = git_repo
    sha = repo.commit_file("file.txt", "one\ntwo\nthree\n", "base")
    repo.file("file.txt").write_text("one\nTWO\nthree\n")

    assert gdb.render_path("HEAD", "file.txt", staged=False) is True

    out = capsys.readouterr().out
    assert f"-[{sha[:9]} Test User] two" in out
    assert "TWO" in out
    assert "Not Committed Yet" in out
    assert "@@ -1,3 +1,3 @@" in out


def test_render_path_staged_diff(git_repo, capsys) -> None:
    """A staged hunk uses the index contents for new-line blame."""
    repo = git_repo
    repo.commit_file("file.txt", "one\ntwo\nthree\n", "base")
    repo.file("file.txt").write_text("one\nTWO\nthree\n")
    repo.run_git("add", "file.txt")

    assert gdb.render_path("HEAD", "file.txt", staged=True) is True

    out = capsys.readouterr().out
    assert "TWO" in out
    assert "Test User" in out
    assert "@@ -1,3 +1,3 @@" in out


@pytest.mark.parametrize("staged", [False, True])
def test_render_path_without_changes_prints_blame(git_repo, capsys, staged) -> None:
    """A path with no diff falls back to plain blame output."""
    repo = git_repo
    repo.commit_file("file.txt", "one\ntwo\n", "base")

    assert gdb.render_path("HEAD", "file.txt", staged=staged) is True

    out = capsys.readouterr().out
    assert "==> file.txt <==" in out
    assert "one" in out
    assert "two" in out


def test_render_path_failure_returns_false(git_repo, capsys) -> None:
    """An invalid revision is reported and rendering fails."""
    repo = git_repo
    repo.commit_file("file.txt", "one\n", "base")
    assert gdb.render_path("does-not-exist", "file.txt", staged=False) is False
    assert capsys.readouterr().err
