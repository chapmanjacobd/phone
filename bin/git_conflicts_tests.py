#!/usr/bin/env pytest
"""Tests for git-conflicts."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("git-conflicts")
_LOADER = importlib.machinery.SourceFileLoader("git_conflicts", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_conflicts", _LOADER)
assert _SPEC is not None
gc = importlib.util.module_from_spec(_SPEC)
sys.modules["git_conflicts"] = gc
_LOADER.exec_module(gc)


def parse(text: str):
    """Parse conflicts from *text*."""
    return gc.parse_conflicts(gc.split_lines(text))


def make_conflict(ours, theirs, base=None):
    """Build a Conflict with empty labels."""
    return gc.Conflict(
        0,
        0,
        list(ours),
        None if base is None else list(base),
        list(theirs),
        {"ours": "", "base": "", "theirs": ""},
    )


class FakeStdin(io.StringIO):
    """A stdin replacement with a configurable tty answer."""

    def __init__(self, tty: bool):
        super().__init__("")
        self._tty = tty

    def isatty(self) -> bool:
        """Report the configured tty state."""
        return self._tty


def scripted_keys(monkeypatch: pytest.MonkeyPatch, keys: list[str], tty: bool) -> None:
    """Answer read_key with *keys* and install a fake stdin."""
    answers = iter(keys)

    def read_key(prompt: str) -> str | None:
        try:
            return next(answers)
        except StopIteration:
            return None

    monkeypatch.setattr(gc, "read_key", read_key)
    monkeypatch.setattr(sys, "stdin", FakeStdin(tty))


def conflicted_repo(
    repo,
    *,
    path: str = "conflict.txt",
    base: str | bytes = "base\n",
    main: str | bytes = "main\n",
    side: str | bytes = "side\n",
    style: str | None = None,
) -> None:
    """Create a real merge conflict for *path*."""
    repo.commit_file(path, base, "base")
    repo.run_git("checkout", "-q", "-b", "side")
    repo.commit_file(path, side, "side")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file(path, main, "main")
    if style is not None:
        repo.run_git("config", "merge.conflictStyle", style)
    merged = repo.run_git("merge", "side", check=False)
    assert merged.returncode != 0
    assert path in repo.output("diff", "--name-only", "--diff-filter=U")


def unmerged(repo, path: str) -> bool:
    """Return whether *path* still has unmerged index entries."""
    return bool(repo.output("ls-files", "-u", "--", path))


def test_parse_two_way_conflict() -> None:
    """A standard two-way conflict exposes both sides and labels."""
    conflicts = parse("<<<<<<< HEAD\nours line\n=======\ntheirs line\n>>>>>>> side\n")
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert (conflict.start, conflict.end) == (0, 4)
    assert conflict.ours == ["ours line\n"]
    assert conflict.base is None
    assert conflict.theirs == ["theirs line\n"]
    assert conflict.labels == {"ours": "HEAD", "base": "", "theirs": "side"}


def test_parse_diff3_conflict_with_base() -> None:
    """A diff3 conflict keeps the base section."""
    conflicts = parse(
        "<<<<<<< ours\n"
        "ours\n"
        "||||||| base label\n"
        "base\n"
        "=======\n"
        "theirs\n"
        ">>>>>>> theirs\n"
    )
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.ours == ["ours\n"]
    assert conflict.base == ["base\n"]
    assert conflict.theirs == ["theirs\n"]
    assert conflict.labels == {
        "ours": "ours",
        "base": "base label",
        "theirs": "theirs",
    }


def test_parse_multiple_conflicts() -> None:
    """Context between conflicts is skipped and every conflict is returned."""
    conflicts = parse(
        "before\n"
        "<<<<<<< a\n"
        "one\n"
        "=======\n"
        "two\n"
        ">>>>>>> b\n"
        "middle\n"
        "<<<<<<< c\n"
        "three\n"
        "=======\n"
        "four\n"
        ">>>>>>> d\n"
        "after\n"
    )
    assert len(conflicts) == 2
    assert conflicts[0].ours == ["one\n"]
    assert conflicts[0].theirs == ["two\n"]
    assert conflicts[1].start == 7
    assert conflicts[1].theirs == ["four\n"]


def test_parse_wide_markers_and_labels() -> None:
    """Markers wider than seven characters keep their width and labels."""
    conflicts = parse(
        "<<<<<<<<< left side\n"
        "a\n"
        "||||||||| common ancestor\n"
        "b\n"
        "=========\n"
        "c\n"
        ">>>>>>>>> right side\n"
    )
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.ours == ["a\n"]
    assert conflict.base == ["b\n"]
    assert conflict.theirs == ["c\n"]
    assert conflict.labels["ours"] == "left side"
    assert conflict.labels["theirs"] == "right side"


def test_parse_crlf_conflict() -> None:
    """CRLF line endings survive parsing and the trailing carriage return is hidden."""
    conflicts = parse("<<<<<<< ours\r\na\r\n=======\r\nb\r\n>>>>>>> theirs\r\n")
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.ours == ["a\r\n"]
    assert conflict.theirs == ["b\r\n"]
    assert gc.bare(conflict.theirs[0]) == "b"


def test_parse_final_line_without_newline() -> None:
    """A closing marker without a trailing newline still terminates the conflict."""
    conflicts = parse("<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs")
    assert len(conflicts) == 1
    assert conflicts[0].theirs == ["b\n"]
    assert conflicts[0].labels["theirs"] == "theirs"


@pytest.mark.parametrize(
    "text",
    [
        "<<<<<<< ours\na\n>>>>>>> theirs\n",
        "<<<<<<< ours\na\n=======\nb\n",
        "<<<<<< ours\na\n=======\nb\n>>>>>>> theirs\n",
        "plain text\n",
        "=======\n>>>>>>> theirs\n",
    ],
)
def test_parse_malformed_or_unterminated_markers_are_ignored(text: str) -> None:
    """Anything that is not a complete conflict is skipped."""
    assert parse(text) == []


def test_marker_pattern_matches_width_and_label() -> None:
    """marker_pattern only accepts the exact marker width."""
    pattern = gc.marker_pattern("<", 7)
    match = pattern.match("<<<<<<< ours")
    assert match is not None
    assert match.group(1) == "ours"
    assert pattern.match("<<<<<< ours") is None
    assert gc.marker_pattern("=", 7).match("=======") is not None


@pytest.mark.parametrize(
    ("ours", "theirs", "base", "expected"),
    [
        (["same\n"], ["same\n"], None, ("o", "both sides are identical")),
        (["base\n"], ["new\n"], ["base\n"], ("t", "only theirs changed")),
        (["new\n"], ["base\n"], ["base\n"], ("o", "only ours changed")),
        (["a\n"], ["a\n", "b\n"], None, ("t", "theirs only adds lines to ours")),
        (["a\n", "b\n"], ["a\n"], None, ("o", "ours only adds lines to theirs")),
        ([], [], ["base\n"], ("n", "both sides removed the lines")),
        (["a\n"], ["b\n"], None, (None, "")),
    ],
)
def test_suggestion_covers_trivial_cases(ours, theirs, base, expected) -> None:
    """Trivial conflicts name the safe side, and ambiguous ones suggest nothing."""
    assert gc.suggestion(make_conflict(ours, theirs, base)) == expected


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("o", ["ours\n"]),
        ("t", ["theirs\n"]),
        ("b", ["ours\n", "theirs\n"]),
        ("B", ["theirs\n", "ours\n"]),
        ("a", ["base\n"]),
        ("n", []),
    ],
)
def test_resolution_keys(key: str, expected: list[str]) -> None:
    """Every resolution key selects the expected lines."""
    conflict = make_conflict(["ours\n"], ["theirs\n"], ["base\n"])
    assert gc.resolution(conflict, key) == expected


def test_resolution_unknown_key_and_missing_base() -> None:
    """An unknown key raises and a two-way conflict has no base version."""
    conflict = make_conflict(["ours\n"], ["theirs\n"])
    assert gc.resolution(conflict, "a") == []
    with pytest.raises(KeyError):
        gc.resolution(conflict, "x")


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("o", "main\n"),
        ("t", "side\n"),
        ("b", "main\nside\n"),
        ("B", "side\nmain\n"),
        ("n", ""),
    ],
)
def test_resolving_stages_the_file_by_default(
    git_repo, monkeypatch: pytest.MonkeyPatch, key: str, expected: str
) -> None:
    """Resolved conflicts replace both markers and are staged."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, [key], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == expected
    assert not unmerged(repo, "conflict.txt")
    assert "conflict.txt" in repo.output("diff", "--cached", "--name-only", "HEAD^")


def test_no_stage_leaves_the_resolution_unstaged(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--no-stage writes the chosen side but leaves the path unmerged."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["o"], tty=False)

    assert gc.main(["--no-stage"]) == 0

    assert repo.file("conflict.txt").read_text() == "main\n"
    assert unmerged(repo, "conflict.txt")


def test_skip_leaves_the_conflict_in_place(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Skipping keeps the markers and reports a non-zero status."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["s"], tty=False)

    assert gc.main([]) == 1

    assert "<<<<<<<" in repo.file("conflict.txt").read_text()
    assert unmerged(repo, "conflict.txt")
    assert "left" in capsys.readouterr().out


def test_quit_leaves_the_conflict_in_place(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quitting stops without changing the file."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["q"], tty=False)

    assert gc.main([]) == 1

    assert "<<<<<<<" in repo.file("conflict.txt").read_text()
    assert unmerged(repo, "conflict.txt")


def test_undo_restores_the_previous_file(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Undo restores the unresolved file and a later choice still applies."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["o", "u", "t", ""], tty=True)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "side\n"
    assert not unmerged(repo, "conflict.txt")


def test_diff3_base_resolution(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """The base version from a diff3 conflict can be selected."""
    repo = git_repo
    conflicted_repo(repo, style="diff3")
    assert "|||||||" in repo.file("conflict.txt").read_text()
    scripted_keys(monkeypatch, ["a"], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "base\n"
    assert not unmerged(repo, "conflict.txt")


def test_all_files_are_resolved(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A complete run leaves no unmerged paths behind."""
    repo = git_repo
    repo.commit_file("one.txt", "base one\n", "base one")
    repo.commit_file("two.txt", "base two\n", "base two")
    repo.run_git("checkout", "-q", "-b", "side")
    repo.commit_file("one.txt", "side one\n", "side one")
    repo.commit_file("two.txt", "side two\n", "side two")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("one.txt", "main one\n", "main one")
    repo.commit_file("two.txt", "main two\n", "main two")
    assert repo.run_git("merge", "side", check=False).returncode != 0

    scripted_keys(monkeypatch, ["o", "t"], tty=False)
    assert gc.main([]) == 0

    assert repo.file("one.txt").read_text() == "main one\n"
    assert repo.file("two.txt").read_text() == "side two\n"
    assert repo.output("diff", "--name-only", "--diff-filter=U") == ""


def test_binary_conflict_is_reported_and_skipped(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Binary files are reported and left for git mergetool."""
    repo = git_repo
    conflicted_repo(
        repo,
        path="data.bin",
        base=b"\0base\n",
        main=b"\0main\n",
        side=b"\0side\n",
    )
    scripted_keys(monkeypatch, [], tty=False)

    assert gc.main([]) == 1

    assert "binary file" in capsys.readouterr().out
    assert unmerged(repo, "data.bin")
