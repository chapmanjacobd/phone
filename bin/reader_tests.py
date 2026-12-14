#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for reader.py."""

from __future__ import annotations

import argparse
import os
import shlex
from pathlib import Path

import pytest

import reader
from reader import Paths, natural_key

CH1 = "first\nsecond\nthird\n"
CH2 = "alpha\nbeta\n"
CH10 = "ten\n"
NOTES = "notes\n"


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    root.mkdir()
    (root / "ch1.md").write_text(CH1)
    (root / "ch2.md").write_text(CH2)
    (root / "ch10.md").write_text(CH10)
    (root / "notes.txt").write_text(NOTES)
    (root / "draft.md").write_text("draft\n")
    (root / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "pkg.md").write_text("pkg\n")
    return root


@pytest.fixture()
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


def pager_exit(tmp_path: Path, code: int) -> str:
    """A pager that records nothing and exits with `code`."""
    script = tmp_path / f"pager-exit-{code}.sh"
    script.write_text(f"#!/bin/sh\nexit {code}\n")
    script.chmod(0o755)
    return str(script)


def pager_log(tmp_path: Path, name: str = "opened.log") -> tuple[str, Path]:
    """A pager that appends the path it was asked to show and exits 0."""
    log = tmp_path / name
    script = tmp_path / f"pager-log-{name}.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$1" >> {shlex.quote(str(log))}\n')
    script.chmod(0o755)
    return str(script), log


def pager_stops_at(tmp_path: Path, stop_name: str) -> tuple[str, Path]:
    """A pager that exits 2 when asked for `stop_name`, else 0."""
    log = tmp_path / "opened.log"
    script = tmp_path / "pager-stop.sh"
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$(basename "$1")" >> {shlex.quote(str(log))}\n'
        f'if [ "$(basename "$1")" = {shlex.quote(stop_name)} ]; then exit 2; fi\n'
        "exit 0\n"
    )
    script.chmod(0o755)
    return str(script), log


def opened(log: Path) -> list[str]:
    if not log.exists():
        return []
    return [Path(line).name for line in log.read_text().splitlines()]


def run(root: Path, state: Path, *args: str) -> int:
    return reader.main([str(root), "--state-dir", str(state), *args])


def queue_lines(root: Path, state: Path, capsys, *args: str) -> list[str]:
    assert run(root, state, "--list", *args) == 0
    return [line for line in capsys.readouterr().out.splitlines() if line]


def test_less_pager_gets_quit_on_intr(monkeypatch):
    monkeypatch.setenv("PAGER", "less -R")
    args = argparse.Namespace(pager=None)
    assert reader.pager_command(args) == ["less", "-K", "-R"]


def test_explicit_pager_keeps_its_flags(monkeypatch):
    monkeypatch.setenv("READER_PAGER", "less -S")
    args = argparse.Namespace(pager=None)
    assert reader.pager_command(args) == ["less", "-K", "-S"]


def test_pager_with_quit_on_intr_is_left_alone():
    args = argparse.Namespace(pager="less -K -R")
    assert reader.pager_command(args) == ["less", "-K", "-R"]


def test_default_pager_is_quittable(monkeypatch):
    monkeypatch.delenv("PAGER", raising=False)
    monkeypatch.delenv("READER_PAGER", raising=False)
    args = argparse.Namespace(pager=None)
    assert reader.pager_command(args) == ["less", "-K", "-R", "-S"]


def test_less_gets_queue_position_prompt():
    pager = reader.pager_for_file(["less", "-R", "-S"], "sub/b.md", 3, 12)
    assert pager == ["less", "-R", "-S", "-M", "--prompt=M[3/12] sub/b\\.md — %pB%%"]


def test_queue_prompt_escapes_less_metacharacters():
    pager = reader.pager_for_file(["less"], "a?b:c\\d.md", 1, 1)
    assert pager[-1] == "--prompt=M[1/1] a\\?b\\:c\\\\d\\.md — %pB%%"


def test_queue_prompt_escapes_percent_in_path():
    pager = reader.pager_for_file(["less"], "100% done.md", 1, 1)
    assert pager[-1] == "--prompt=M[1/1] 100%% done\\.md — %pB%%"


def test_user_prompt_is_left_alone():
    for pager in (
        ["less", "-P", "mine"],
        ["less", "--prompt=Mmine"],
        ["less", "-Pmine"],
    ):
        assert reader.pager_for_file(pager, "a.md", 1, 2) == pager


def test_non_less_pager_gets_no_prompt():
    assert reader.pager_for_file(["bat", "--paging=always"], "a.md", 1, 2) == [
        "bat",
        "--paging=always",
    ]


def test_pipe_prompt_omits_percent():
    pager = reader.pager_for_file(["less"], "a.md", 1, 2, percent=False)
    assert pager[-1] == "--prompt=M[1/2] a\\.md"


def test_reader_passes_queue_position_to_less(tree, state, tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "less.argv"
    fake = bindir / "less"
    fake.write_text(
        f"#!/bin/sh\n{{ printf '%s|' \"$@\"; echo; }} >> {shlex.quote(str(log))}\n"
    )
    fake.chmod(0o755)
    assert run(tree, state, "--include", "ch*", "--pager", str(fake)) == 0
    lines = log.read_text().splitlines()
    assert len(lines) == 3
    assert "--prompt=M[1/3] ch1\\.md — %pB%%|" in lines[0]
    assert "--prompt=M[2/3] ch2\\.md — %pB%%|" in lines[1]
    assert "--prompt=M[3/3] ch10\\.md — %pB%%|" in lines[2]


def test_natural_key_orders_numbered_files():
    names = ["ch10.md", "ch2.md", "ch1.md", "ch20.md"]
    assert sorted(names, key=natural_key) == ["ch1.md", "ch2.md", "ch10.md", "ch20.md"]


def test_default_queue_is_sorted_skips_binary_and_vendored(tree, state, capsys):
    out = queue_lines(tree, state, capsys)
    assert [line[2:] for line in out] == [
        "ch1.md",
        "ch2.md",
        "ch10.md",
        "draft.md",
        "notes.txt",
    ]
    assert out[0] == "> ch1.md"
    assert all(line[0] == " " for line in out[1:])


def test_depth_limits_recursive_queue(tree, state, capsys):
    nested = tree / "nested"
    nested.mkdir()
    (nested / "one.md").write_text("one\n")
    deeper = nested / "deeper"
    deeper.mkdir()
    (deeper / "two.md").write_text("two\n")

    out = queue_lines(tree, state, capsys, "--depth", "0")
    assert [line[2:] for line in out] == [
        "ch1.md",
        "ch2.md",
        "ch10.md",
        "draft.md",
        "notes.txt",
    ]

    out = queue_lines(tree, state, capsys, "--depth", "1")
    assert [line[2:] for line in out] == [
        "ch1.md",
        "ch2.md",
        "ch10.md",
        "draft.md",
        "nested/one.md",
        "notes.txt",
    ]


def test_include_and_exclude_globs(tree, state, capsys):
    out = queue_lines(tree, state, capsys, "--include", "*.md", "--exclude", "draft*")
    assert [line[2:] for line in out] == ["ch1.md", "ch2.md", "ch10.md"]


def test_sort_by_mtime(tree, state, capsys):
    os.utime(tree / "ch1.md", (1_000_000, 1_000_000))
    os.utime(tree / "ch10.md", (2_000_000, 2_000_000))
    os.utime(tree / "ch2.md", (3_000_000, 3_000_000))
    out = queue_lines(tree, state, capsys, "--include", "ch*", "--sort", "mtime")
    assert [line[2:] for line in out] == ["ch1.md", "ch10.md", "ch2.md"]


def test_list_marks_first_file_as_next(tree, state, capsys):
    out = queue_lines(tree, state, capsys, "--include", "*.md", "--exclude", "draft*")
    assert out[0] == "> ch1.md"
    assert out[1] == "  ch2.md"


def test_quit_marks_seen_and_advances(tree, state, tmp_path):
    pager, log = pager_log(tmp_path)
    assert (
        run(tree, state, "--include", "*.md", "--exclude", "draft*", "--pager", pager)
        == 0
    )
    assert opened(log) == ["ch1.md", "ch2.md", "ch10.md"]


def test_interrupt_keeps_cursor_and_stops(tree, state, tmp_path):
    pager = pager_exit(tmp_path, 2)
    assert (
        run(tree, state, "--include", "*.md", "--exclude", "draft*", "--pager", pager)
        == 130
    )
    pager, log = pager_log(tmp_path)
    assert (
        run(tree, state, "--include", "*.md", "--exclude", "draft*", "--pager", pager)
        == 0
    )
    assert opened(log)[0] == "ch1.md"


def test_interrupt_resumes_unfinished_file_before_earlier_unseen_files(tmp_path, state):
    root = tmp_path / "books"
    root.mkdir()
    for name in ("a.md", "b.md", "c.md"):
        (root / name).write_text(f"{name}\n")
    pager, log = pager_stops_at(tmp_path, "b.md")
    assert run(root, state, "--pager", pager) == 130
    assert opened(log) == ["a.md", "b.md"]
    (root / "aa.md").write_text("aa.md\n")
    pager, log = pager_log(tmp_path, "second.log")
    assert run(root, state, "--pager", pager) == 0
    # b.md is resumed first, then the run wraps and drains earlier unseen files.
    assert opened(log) == ["b.md", "c.md", "aa.md"]
    assert run(root, state, "--pager", pager) == 1


def test_new_file_inserted_before_seen_files_is_read_next(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    (tree / "ch0.md").write_text("zero\n")
    pager, log = pager_log(tmp_path, "second.log")
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert opened(log) == ["ch0.md"]


def test_pager_failure_does_not_mark_seen(tree, state, tmp_path):
    pager = pager_exit(tmp_path, 1)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 1


def test_pager_failure_keeps_file_pending(tree, state, tmp_path, capsys):
    pager = pager_exit(tmp_path, 1)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 1
    out = queue_lines(tree, state, capsys, "--include", "ch*")
    assert out[0] == "> ch1.md"


def test_nothing_to_read_exits_1(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 1


def test_state_stores_relative_paths(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    paths = Paths.for_root(tree, state)
    assert paths.seen.read_text().splitlines() == ["ch1.md", "ch2.md", "ch10.md"]
    assert paths.root_file.read_text().strip() == str(tree.resolve())


def test_deleted_seen_file_is_pruned_without_rereading_others(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    (tree / "ch10.md").unlink()
    pager, log = pager_log(tmp_path, "second.log")
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 1
    assert opened(log) == []
    assert Paths.for_root(tree, state).seen.read_text().splitlines() == [
        "ch1.md",
        "ch2.md",
    ]


def test_missing_root_does_not_destroy_state(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    seen = Paths.for_root(tree, state).seen
    before = seen.read_text()
    moved = tmp_path / "gone"
    tree.rename(moved)
    try:
        assert run(tree, state, "--include", "ch*", "--pager", pager) == 2
        assert seen.read_text() == before
    finally:
        moved.rename(tree)


def test_forget_puts_matching_files_back(tree, state, tmp_path, capsys):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(tree, state, "--forget", "ch*") == 0
    out = queue_lines(tree, state, capsys, "--include", "ch*")
    assert [line[2:] for line in out] == ["ch1.md", "ch2.md", "ch10.md"]
    assert out[0] == "> ch1.md"


def test_reset_clears_progress(tree, state, tmp_path, capsys):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(tree, state, "--reset") == 0
    out = queue_lines(tree, state, capsys, "--include", "ch*")
    assert out[0] == "> ch1.md"
    assert all(line[0] == " " for line in out[1:])
    assert out[0] == "> ch1.md"


def test_rewind_marks_last_files_pending_again(tree, state, tmp_path, capsys):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(tree, state, "--rewind", "2") == 0
    out = queue_lines(tree, state, capsys, "--include", "ch*")
    assert [(line[0], line[2:]) for line in out] == [
        ("✓", "ch1.md"),
        (">", "ch2.md"),
        (" ", "ch10.md"),
    ]


def test_last_reopens_most_recent_file(tree, state, tmp_path):
    pager, log = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(tree, state, "--include", "ch*", "--last", "--pager", pager) == 0
    assert opened(log)[-1] == "ch10.md"


def test_print_reports_next_path_without_consuming_it(tree, state, tmp_path, capsys):
    _, log = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--print") == 0
    assert capsys.readouterr().out.strip() == str((tree / "ch1.md").resolve())
    assert opened(log) == []
    out = queue_lines(tree, state, capsys, "--include", "ch*")
    assert out[0] == "> ch1.md"


def test_overlap_shows_tail_of_previous_file(tree, state, tmp_path):
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch1.md", "--pager", pager) == 0
    captured = tmp_path / "pager-stdin"
    script = tmp_path / "pager-capture.sh"
    script.write_text(f"#!/bin/sh\ncat > {shlex.quote(str(captured))}\n")
    script.chmod(0o755)
    assert (
        run(tree, state, "--include", "ch2*", "--overlap", "1", "--pager", str(script))
        == 0
    )
    assert captured.read_text() == "third\n" + CH2


def test_two_roots_seen_lists_are_independent(tree, state, tmp_path, capsys):
    other = tmp_path / "other"
    other.mkdir()
    (other / "one.md").write_text("1\n")
    (other / "two.md").write_text("2\n")
    pager, _ = pager_log(tmp_path)
    assert run(tree, state, "--include", "ch*", "--pager", pager) == 0
    assert run(other, state, "--pager", pager) == 0
    assert reader.main([str(other), "--state-dir", str(state), "--list"]) == 0
    assert capsys.readouterr().out.splitlines() == ["✓ one.md", "✓ two.md"]


def test_direct_filenames_are_read_independently(tree, state, tmp_path):
    pager, log = pager_log(tmp_path)
    assert (
        reader.main(
            [
                str(tree / "ch2.md"),
                str(tree / "ch1.md"),
                "--state-dir",
                str(state),
                "--pager",
                pager,
            ]
        )
        == 0
    )
    assert opened(log) == ["ch2.md", "ch1.md"]


def test_direct_filename_state_tracks_the_file(tree, state, tmp_path, capsys):
    pager, _ = pager_log(tmp_path)
    filename = tree / "ch2.md"
    assert run(filename, state, "--pager", pager) == 0
    paths = Paths.for_root(filename, state)
    assert paths.seen.read_text().splitlines() == ["ch2.md"]
    assert paths.root_file.read_text().strip() == str(filename.resolve())

    assert run(filename, state, "--list") == 0
    assert capsys.readouterr().out.splitlines() == ["✓ ch2.md"]
