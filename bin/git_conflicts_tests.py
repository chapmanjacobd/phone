#!/usr/bin/env pytest
"""Tests for git-conflicts."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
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


def recording_keys(monkeypatch: pytest.MonkeyPatch, keys: list[str]) -> list[str]:
    """Answer read_key with *keys* and collect every prompt it received."""
    answers = iter(keys)
    prompts: list[str] = []

    def read_key(prompt: str) -> str | None:
        prompts.append(prompt)
        try:
            return next(answers)
        except StopIteration:
            return None

    monkeypatch.setattr(gc, "read_key", read_key)
    return prompts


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
        (
            ["\n"],
            [],
            ["skippedCherryPicks = false\n"],
            ("n", "both sides only leave empty lines"),
        ),
        (
            [],
            ["\n"],
            ["skippedCherryPicks = false\n"],
            ("n", "both sides only leave empty lines"),
        ),
        (
            [" \n"],
            ["\t\n"],
            ["skippedCherryPicks = false\n"],
            ("n", "both sides only leave empty lines"),
        ),
        (
            ["\n"],
            ["\n"],
            ["skippedCherryPicks = false\n"],
            ("n", "both sides only leave empty lines"),
        ),
        (["a\n"], ["b\n"], None, (None, "")),
    ],
)
def test_suggestion_covers_trivial_cases(ours, theirs, base, expected) -> None:
    """Trivial conflicts name the safe side, and ambiguous ones suggest nothing."""
    assert gc.suggestion(make_conflict(ours, theirs, base)) == expected


@pytest.mark.parametrize(
    ("ours", "theirs", "base", "expected"),
    [
        (
            [],
            ["new\n", "base\n"],
            ["base\n"],
            ("m", "both sides changed different lines"),
        ),
        (
            ["new\n", "base\n"],
            [],
            ["base\n"],
            ("m", "both sides changed different lines"),
        ),
        ([], ["base\n"], ["base\n"], ("o", "only ours changed")),
        (["base\n"], [], ["base\n"], ("t", "only theirs changed")),
        (["x\n"], ["y\n"], ["base\n"], (None, "")),
    ],
)
def test_suggestion_merges_when_both_sides_changed_different_lines(
    ours, theirs, base, expected
) -> None:
    """A deletion on one side and an addition on the other are merged, not sided."""
    assert gc.suggestion(make_conflict(ours, theirs, base)) == expected


def test_suggestion_names_overlapping_deletions() -> None:
    """A merge that only unions deletions does not claim the sides differ."""
    conflict = make_conflict([], ["a\n", "c\n"], ["a\n", "b\n", "c\n"])

    assert gc.suggestion(conflict) == ("m", "both sides delete overlapping lines")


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


TMUX_BASE = [
    'set-option -gw window-status-current-format "#I:#W "\n',
    "set-option -g window-status-current-style fg=default,bold,bg=#e2e2e2\n",
    (
        "if-shell '[[ -n \"$SSH_TTY\" ]]' 'set-option -g window-status-style "
        "fg=#444444; set-option -g window-status-current-style fg=#444444,bold'\n"
    ),
    "\n",
    "bind t new-window -a -c '#{pane_current_path}'\n",
]
TMUX_ADDED = [
    "# Termux does not report its background, so tmux treats that client as dark and\n",
    "# draws the pale dark-theme colours on a light screen. Both terminals use a\n",
    "# light theme, so force the one kitty already detects.\n",
    "set -g theme light\n",
    "\n",
]


def test_merge_applies_a_deletion_and_an_insertion_independently() -> None:
    """Deleting lines on one side and prepending to them on the other keeps only the additions."""
    conflict = make_conflict([], TMUX_ADDED + TMUX_BASE, TMUX_BASE)

    assert gc.resolution(conflict, "m") == TMUX_ADDED


@pytest.mark.parametrize(
    ("ours", "theirs", "base", "expected"),
    [
        (
            ["A\n", "b\n", "c\n"],
            ["a\n", "b\n", "C\n"],
            ["a\n", "b\n", "c\n"],
            ["A\n", "b\n", "C\n"],
        ),
        (["a\n", "b\n"], ["a\n", "b\n", "c\n"], ["a\n", "b\n"], ["a\n", "b\n", "c\n"]),
        ([], ["a\n", "b\n"], ["a\n", "b\n"], []),
        (["a\n", "b\n"], [], ["a\n", "b\n"], []),
    ],
)
def test_merge_combines_edits_that_touch_different_lines(
    ours, theirs, base, expected
) -> None:
    """Non-overlapping changes from both sides are both kept."""
    assert gc.resolution(make_conflict(ours, theirs, base), "m") == expected


@pytest.mark.parametrize(
    ("ours", "theirs", "base", "expected"),
    [
        # One side drops the whole block; the other drops one line in it.
        ([], ["a\n", "c\n"], ["a\n", "b\n", "c\n"], []),
        # The deletions cover the block from either end.
        (["c\n"], ["a\n"], ["a\n", "b\n", "c\n"], []),
        # Adjacent deletions remove everything without overlapping.
        (["c\n", "d\n"], ["a\n", "b\n"], ["a\n", "b\n", "c\n", "d\n"], []),
        # A later deletion inside the merged range is swallowed with it.
        (
            ["a\n", "e\n", "g\n"],
            ["a\n"],
            ["a\n", "b\n", "c\n", "d\n", "e\n", "f\n", "g\n"],
            ["a\n"],
        ),
    ],
)
def test_merge_combines_overlapping_deletions(ours, theirs, base, expected) -> None:
    """Deleting the same base lines on both sides composes to their union."""
    assert gc.resolution(make_conflict(ours, theirs, base), "m") == expected


def test_merge_rejects_a_rewrite_inside_overlapping_deletions() -> None:
    """A line rewritten inside a block the other side deletes has nowhere to go."""
    conflict = make_conflict(["c\n", "X\n"], ["a\n"], ["a\n", "b\n", "c\n", "d\n"])

    with pytest.raises(gc.MergeConflict):
        gc.resolution(conflict, "m")


def test_merge_reports_the_same_line_changed_differently() -> None:
    """When both sides rewrite one line, there is nothing deterministic to combine."""
    with pytest.raises(gc.MergeConflict):
        gc.resolution(make_conflict(["x\n"], ["y\n"], ["base\n"]), "m")


def test_merge_rejects_an_insertion_inside_deleted_lines() -> None:
    """An insertion anchored inside a block the other side deleted has nowhere to go."""
    conflict = make_conflict([], ["a\n", "new\n", "b\n"], ["a\n", "b\n"])

    with pytest.raises(gc.MergeConflict):
        gc.resolution(conflict, "m")


def test_merge_requires_a_base() -> None:
    """A two-way conflict cannot say which lines are additions."""
    with pytest.raises(gc.MergeConflict):
        gc.resolution(make_conflict(["a\n"], ["b\n"]), "m")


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
    scripted_keys(monkeypatch, [key, ""], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == expected
    assert not unmerged(repo, "conflict.txt")
    assert "conflict.txt" in repo.output("diff", "--cached", "--name-only", "HEAD^")


def test_resolution_matching_head_is_noted(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Taking HEAD's side says the resolution leaves the file unchanged."""
    conflicted_repo(git_repo)
    scripted_keys(monkeypatch, ["o", ""], tty=False)

    assert gc.main([]) == 0

    assert "matches HEAD" in capsys.readouterr().out


def test_resolution_changing_head_has_no_note(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A resolution that changes the file says nothing about HEAD."""
    conflicted_repo(git_repo)
    scripted_keys(monkeypatch, ["t", ""], tty=False)

    assert gc.main([]) == 0

    assert "matches HEAD" not in capsys.readouterr().out


def resolve_path(
    tmp_path: Path, text: str, keys: list[str], monkeypatch: pytest.MonkeyPatch
):
    """Run resolve_file on a scratch file and return its result and the file."""
    path = tmp_path / "conflict.txt"
    path.write_text(text)
    scripted_keys(monkeypatch, keys, tty=True)
    result = gc.resolve_file(
        str(tmp_path),
        str(path),
        "conflict.txt",
        "conflict.txt",
        gc.Options(False, False),
        gc.Style(False),
    )
    return result, path


def test_action_key_only_previews_until_enter_confirms(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An action key shows the result but leaves the file untouched."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["t", "q"], tty=False)

    assert gc.main([]) == 1

    assert "<<<<<<<" in repo.file("conflict.txt").read_text()
    assert "result — take theirs (t): 1 line(s)" in capsys.readouterr().out


def test_preview_can_change_before_confirming(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the side previewed when Enter is pressed gets written."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["t", "b", "o", ""], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "main\n"


def test_preview_prompt_keeps_the_full_legend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A preview keeps the merge key and the other actions in the legend."""
    text = "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"
    path = tmp_path / "conflict.txt"
    path.write_text(text)
    prompts = recording_keys(monkeypatch, ["b", "q"])

    gc.resolve_file(
        str(tmp_path),
        str(path),
        "conflict.txt",
        "conflict.txt",
        gc.Options(False, False),
        gc.Style(False),
    )

    assert "Enter previews the suggestion" in prompts[0]
    assert "[m]erge" in prompts[0]
    assert "Enter confirms selection" in prompts[1]
    assert "[m]erge" in prompts[1]


def test_notice_is_followed_by_a_bare_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A notice re-asks immediately, without adding a blank line first."""
    text = "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"
    path = tmp_path / "conflict.txt"
    path.write_text(text)
    prompts = recording_keys(monkeypatch, ["x", "q"])

    gc.resolve_file(
        str(tmp_path),
        str(path),
        "conflict.txt",
        "conflict.txt",
        gc.Options(False, False),
        gc.Style(False),
    )

    assert prompts[1] == " > "


def test_default_view_is_a_diff_with_plus_and_minus(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The default view shows base→side diffs instead of the raw markers."""
    conflict = make_conflict(
        ["function wt\n", "lb play video -L1\n"],
        ["function wt --wraps='lb'\n", "/home/user/.local/bin/lb play video\n"],
        ["function wt\n", "/home/user/.local/bin/lb play video\n"],
    )

    gc.show(conflict, "wt.fish", 1, 1, False, True, gc.Style(False))
    out = capsys.readouterr().out

    assert "<<<<<<<" not in out
    assert "--- base → ours ---" in out
    assert "- /home/user/.local/bin/lb play video" in out
    assert "+ lb play video -L1" in out
    assert "--- base → theirs ---" in out
    assert "- function wt" in out
    assert "+ function wt --wraps='lb'" in out


def test_key_legend_names_merge_and_enter_in_both_states() -> None:
    """The legend keeps the merge key visible before and after a preview."""
    idle = gc.key_legend(False)
    previewing = gc.key_legend(True)

    assert "[m]erge" in idle
    assert "[m]erge" in previewing
    assert "Enter previews the suggestion" in idle
    assert "Enter confirms selection" in previewing


def test_header_says_whether_merge_is_available(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The conflict header advertises m before the key is pressed."""
    cases = [
        (make_conflict(["A\n", "b\n"], ["a\n", "B\n"], ["a\n", "b\n"]), "merge: ready"),
        (make_conflict(["x\n"], ["y\n"], ["base\n"]), "merge: overlaps"),
        (make_conflict(["x\n"], ["y\n"]), "merge: no base"),
    ]
    for conflict, status in cases:
        gc.show(conflict, "conflict.txt", 1, 1, False, False, gc.Style(False))
        assert status in capsys.readouterr().out


def test_raw_view_keeps_the_conflict_markers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Turning the diff view off shows the original three-way markers."""
    conflict = make_conflict(["ours\n"], ["theirs\n"], ["base\n"])

    gc.show(conflict, "conflict.txt", 1, 1, False, False, gc.Style(False))
    out = capsys.readouterr().out

    assert "<<<<<<< ours" in out
    assert "||||||| base" in out
    assert "=======" in out
    assert ">>>>>>> theirs" in out


def test_d_toggles_the_raw_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pressing d switches the next rendering to the raw conflict markers."""
    text = "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"

    resolve_path(tmp_path, text, ["d", "q"], monkeypatch)
    out = capsys.readouterr().out

    assert "--- ours → theirs ---" in out
    assert "<<<<<<< ours" in out


def test_raw_flag_starts_in_the_raw_view(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--raw skips the diff view for the first rendering."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["q"], tty=False)

    assert gc.main(["--raw"]) == 1

    out = capsys.readouterr().out
    assert "<<<<<<< ours" in out
    assert "--- base" not in out


def test_inline_segments_mark_only_the_changed_words() -> None:
    """Word-sized segments reconstruct the lines and flag only what differs."""
    old_parts, new_parts = gc.inline_segments("a bb c", "a xx c")

    assert "".join(text for text, _ in old_parts) == "a bb c"
    assert "".join(text for text, _ in new_parts) == "a xx c"
    assert [text for text, changed in old_parts if changed] == ["bb"]
    assert [text for text, changed in new_parts if changed] == ["xx"]


def test_constructed_base_label_is_hidden(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """git's reconstructed-base label stays out of both views."""
    conflict = make_conflict(["ours\n"], ["theirs\n"], ["base\n"])
    conflict.labels = {
        "ours": "HEAD",
        "base": "constructed fake ancestor",
        "theirs": "side",
    }

    gc.show(conflict, "conflict.txt", 1, 1, False, True, gc.Style(False))
    diff_out = capsys.readouterr().out
    assert "constructed fake ancestor" not in diff_out
    assert "--- base → ours (HEAD) ---" in diff_out

    gc.show(conflict, "conflict.txt", 1, 1, False, False, gc.Style(False))
    raw_out = capsys.readouterr().out
    assert "constructed fake ancestor" not in raw_out
    assert "||||||| base" in raw_out


def test_delta_renders_the_diff_when_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A delta on PATH supplies the colored diff instead of the built-in one."""
    delta = tmp_path / "delta"
    delta.write_text("#!/bin/sh\nprintf 'delta-output\\n'\ncat\n")
    delta.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    conflict = make_conflict(["old\n"], ["new\n"])
    gc.show(conflict, "conflict.txt", 1, 1, False, True, gc.Style(True))
    out = capsys.readouterr().out

    assert "delta-output" in out
    assert "-old" in out
    assert "+new" in out


def test_builtin_diff_is_the_fallback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without delta, the built-in renderer still colors the diff."""
    monkeypatch.setattr(gc.shutil, "which", lambda name: None)

    conflict = make_conflict(["old\n"], ["new\n"])
    gc.show(conflict, "conflict.txt", 1, 1, False, True, gc.Style(True))
    out = capsys.readouterr().out

    assert "\033[31m- " in out
    assert "\033[32m+ " in out


def test_failed_delta_falls_back_to_the_builtin_renderer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A delta that errors does not lose the diff."""
    delta = tmp_path / "delta"
    delta.write_text("#!/bin/sh\nexit 1\n")
    delta.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    conflict = make_conflict(["old\n"], ["new\n"])
    gc.show(conflict, "conflict.txt", 1, 1, False, True, gc.Style(True))
    out = capsys.readouterr().out

    assert "\033[31m- " in out
    assert "\033[32m+ " in out


def test_undo_cancels_a_preview_without_undoing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first u after a preview only clears it; the earlier choice stays."""
    text = (
        "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"
        "middle\n"
        "<<<<<<< ours\nthree\n=======\nfour\n>>>>>>> theirs\n"
    )

    (_, _, left, _), path = resolve_path(
        tmp_path, text, ["o", "", "t", "u", "o", ""], monkeypatch
    )

    assert left == 0
    assert path.read_text() == "one\nmiddle\nthree\n"


def test_edit_opens_the_previewed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """e applies the preview before handing the file to the editor."""
    text = "<<<<<<< ours\nmain\n=======\nside\n>>>>>>> theirs\n"
    seen = {}

    def fake_edit(path: str, line_no: int) -> int:
        seen["text"] = Path(path).read_text()
        seen["line_no"] = line_no
        return 0

    monkeypatch.setattr(gc, "edit_file", fake_edit)

    (_, _, left, _), path = resolve_path(tmp_path, text, ["t", "e"], monkeypatch)

    assert left == 0
    assert seen == {"text": "side\n", "line_no": 1}
    assert path.read_text() == "side\n"


def test_no_prompt_after_the_last_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Finishing the last conflict does not stop for another confirmation."""
    text = "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"

    (resolved, _, left, _), path = resolve_path(tmp_path, text, ["o", ""], monkeypatch)

    assert (resolved, left) == (1, 0)
    assert path.read_text() == "one\n"
    assert "resolution(s) applied" not in capsys.readouterr().out


def test_recommended_suggestion_needs_enter_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first Enter previews the suggested side and the second writes it."""
    text = "<<<<<<< ours\nline\n=======\nline\nextra\n>>>>>>> theirs\n"

    (resolved, _, left, _), path = resolve_path(tmp_path, text, ["", "q"], monkeypatch)
    assert (resolved, left) == (0, 1)
    assert "<<<<<<<" in path.read_text()

    (resolved, _, left, _), path = resolve_path(
        tmp_path, text, ["", "", "q"], monkeypatch
    )
    assert (resolved, left) == (1, 0)
    assert path.read_text() == "line\nextra\n"


def test_enter_reuses_the_previous_choice_without_a_suggestion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing suggested, the first Enter previews the previous side."""
    text = (
        "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"
        "middle\n"
        "<<<<<<< ours\nthree\n=======\nfour\n>>>>>>> theirs\n"
    )

    (resolved, _, left, _), path = resolve_path(
        tmp_path, text, ["o", "", "", "", "q"], monkeypatch
    )

    assert (resolved, left) == (2, 0)
    assert path.read_text() == "one\nmiddle\nthree\n"


def test_enter_without_a_suggestion_or_previous_choice_asks_for_a_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bare first Enter cannot preview anything and re-prompts."""
    text = "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"

    (resolved, _, left, _), path = resolve_path(
        tmp_path, text, ["", "o", "", "q"], monkeypatch
    )

    assert (resolved, left) == (1, 0)
    assert path.read_text() == "one\n"


def test_no_stage_leaves_the_resolution_unstaged(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--no-stage writes the chosen side but leaves the path unmerged."""
    repo = git_repo
    conflicted_repo(repo)
    scripted_keys(monkeypatch, ["o", ""], tty=False)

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


def test_undo_restores_the_previous_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Undo restores the last resolution, and the conflict can be resolved again."""
    text = (
        "<<<<<<< ours\none\n=======\ntwo\n>>>>>>> theirs\n"
        "middle\n"
        "<<<<<<< ours\nthree\n=======\nfour\n>>>>>>> theirs\n"
    )

    (_, _, left, _), path = resolve_path(
        tmp_path, text, ["o", "", "u", "t", "", "t", ""], monkeypatch
    )

    assert left == 0
    assert path.read_text() == "two\nmiddle\nfour\n"


def test_diff3_base_resolution(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """The base version from a diff3 conflict can be selected."""
    repo = git_repo
    conflicted_repo(repo, style="diff3")
    assert "|||||||" in repo.file("conflict.txt").read_text()
    scripted_keys(monkeypatch, ["a", ""], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "base\n"
    assert not unmerged(repo, "conflict.txt")


def test_m_key_writes_the_merged_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """m keeps the additions of the side that did not delete the lines."""
    text = (
        "<<<<<<< ours\n||||||| base\none\ntwo\n=======\nnew\none\ntwo\n>>>>>>> theirs\n"
    )

    (resolved, _, left, _), path = resolve_path(tmp_path, text, ["m", ""], monkeypatch)

    assert (resolved, left) == (1, 0)
    assert path.read_text() == "new\n"
    assert "merged changes (m): 1 line(s)" in capsys.readouterr().out


def test_m_key_explains_overlapping_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """m declines instead of guessing when both sides rewrote the same line."""
    text = "<<<<<<< ours\nours\n||||||| base\nbase\n=======\ntheirs\n>>>>>>> theirs\n"

    (resolved, _, left, _), path = resolve_path(
        tmp_path, text, ["m", "o", "", "q"], monkeypatch
    )

    assert (resolved, left) == (1, 0)
    assert path.read_text() == "ours\n"
    assert "cannot merge" in capsys.readouterr().out


def test_failed_merge_clears_the_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """After m refuses, Enter cannot silently confirm the earlier preview."""
    text = "<<<<<<< ours\nours\n||||||| base\nbase\n=======\ntheirs\n>>>>>>> theirs\n"

    (_, _, left, _), path = resolve_path(
        tmp_path, text, ["b", "m", "", "q"], monkeypatch
    )
    out = capsys.readouterr().out

    assert left == 1
    assert "<<<<<<<" in path.read_text()
    assert "cannot merge" in out
    assert "merge by hand" in out
    assert "preview cleared" in out


def test_m_resolves_a_modify_delete_conflict(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tmux case end to end: ours deletes the block, theirs adds to it."""
    repo = git_repo
    conflicted_repo(repo, base="a\nb\n", main="", side="new\na\nb\n", style="diff3")
    scripted_keys(monkeypatch, ["m", ""], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "new\n"
    assert not unmerged(repo, "conflict.txt")


def test_m_reads_a_two_way_base_from_the_index(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m works when the file has no base section, using index stage 1."""
    repo = git_repo
    conflicted_repo(repo, base="a\nb\n", main="", side="new\na\nb\n")
    assert "|||||||" not in repo.file("conflict.txt").read_text()
    scripted_keys(monkeypatch, ["m", ""], tty=False)

    assert gc.main([]) == 0

    assert repo.file("conflict.txt").read_text() == "new\n"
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

    scripted_keys(monkeypatch, ["o", "", "t", ""], tty=False)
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


def test_markerless_unmerged_file_is_not_staged(
    git_repo, capsys: pytest.CaptureFixture[str]
) -> None:
    """A modify/delete conflict needs an explicit resolution outside this tool."""
    repo = git_repo
    repo.commit_file("conflict.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "side")
    repo.commit_file("conflict.txt", "side\n", "side")
    repo.run_git("checkout", "-q", "main")
    repo.run_git("rm", "conflict.txt")
    repo.run_git("commit", "-qm", "delete conflict")
    assert repo.run_git("merge", "side", check=False).returncode != 0
    assert repo.file("conflict.txt").read_text() == "side\n"

    assert gc.main([]) == 1

    assert unmerged(repo, "conflict.txt")
    assert "no conflict markers" in capsys.readouterr().out


def test_explicit_path_must_stay_inside_the_worktree(
    git_repo, capsys: pytest.CaptureFixture[str]
) -> None:
    """Explicit paths outside the worktree and symlinks are rejected."""
    repo = git_repo
    outside = repo.path.parent / "outside-conflict.txt"
    text = "<<<<<<< ours\nkeep\n=======\nother\n>>>>>>> theirs\n"
    outside.write_text(text)

    with pytest.raises(SystemExit, match="inside the Git worktree"):
        gc.main([str(outside)])
    assert outside.read_text() == text

    linked = repo.file("linked.txt")
    linked.symlink_to(outside)
    with pytest.raises(SystemExit, match="inside the Git worktree"):
        gc.main(["linked.txt"])
    assert outside.read_text() == text
    assert capsys.readouterr().out == ""


def test_failed_editor_restores_the_preview(
    git_repo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """A failed editor must not silently accept the preview it was given."""
    repo = git_repo
    conflicted_repo(repo)
    editor = tmp_path / "failed-editor"
    editor.write_text("#!/bin/sh\nexit 7\n")
    editor.chmod(0o755)
    monkeypatch.setenv("VISUAL", str(editor))
    monkeypatch.setenv("EDITOR", str(editor))
    scripted_keys(monkeypatch, ["o", "e"], tty=False)

    assert gc.main([]) == 1

    assert unmerged(repo, "conflict.txt")
    assert "<<<<<<<" in repo.file("conflict.txt").read_text()
    assert "editor exited with status 7" in capsys.readouterr().out
