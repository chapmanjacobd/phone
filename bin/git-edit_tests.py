#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-edit's path-history arguments."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("git-edit")
ENV = os.environ.copy()
ENV["GIT_CONFIG_GLOBAL"] = os.devnull
ENV["GIT_CONFIG_SYSTEM"] = os.devnull
ENV["GIT_EDITOR"] = "true"
ENV["GIT_TERMINAL_PROMPT"] = "0"


def git(repo: Path, *args: str, input: str | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        input=input,
        text=True,
        capture_output=True,
        env=ENV,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{proc.stderr}")
    return proc.stdout


def edit(repo: Path, *args: str, answer: str = "n\n") -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo,
        input=answer,
        text=True,
        capture_output=True,
        env=ENV,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc


def commit_file(repo: Path, name: str, text: str, message: str) -> None:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-qm", message)


def show(repo: Path, spec: str) -> str:
    return git(repo, "show", spec)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "Test")
    git(path, "config", "user.email", "test@example.com")
    return path


def test_path_only_edits_latest_commit_touching_it(repo: Path) -> None:
    commit_file(repo, "f", "v1\n", "f: one")
    commit_file(repo, "other", "o1\n", "other: one")
    commit_file(repo, "f", "v2\n", "f: two")
    commit_file(repo, "other", "o2\n", "other: two")

    edit(repo, "f")

    assert show(repo, "HEAD:f") == "v1\n"
    assert (repo / "f").read_text() == "v1\n"
    assert "v2" in git(repo, "stash", "show", "-p")


@pytest.mark.parametrize(
    ("suffix", "line2", "line8"),
    [
        ("^", "A", "8"),
        ("~1", "A", "8"),
        ("^^", "2", "B"),
        ("~2", "2", "B"),
    ],
)
def test_path_suffix_walks_back_through_path_history(repo: Path, suffix: str, line2: str, line8: str) -> None:
    lines = [f"{n}\n" for n in range(1, 21)]
    commit_file(repo, "f", "".join(lines), "add f")
    lines[1] = "A\n"
    commit_file(repo, "f", "".join(lines), "A")
    lines[7] = "B\n"
    commit_file(repo, "f", "".join(lines), "B")
    commit_file(repo, "other", "unrelated\n", "unrelated")
    lines[17] = "C\n"
    commit_file(repo, "f", "".join(lines), "C")

    edit(repo, f"f{suffix}")

    lines = show(repo, "HEAD:f").splitlines()
    assert (lines[1], lines[7], lines[17]) == (line2, line8, "C")


def test_double_dash_forces_path_named_like_a_ref(repo: Path) -> None:
    commit_file(repo, "base", "base\n", "base")
    commit_file(repo, "HEAD", "before\n", "add HEAD file")
    commit_file(repo, "other", "before\n", "add other")
    (repo / "HEAD").write_text("after\n")
    (repo / "other").write_text("after\n")
    git(repo, "commit", "-qam", "change HEAD and other")
    commit_file(repo, "base", "later\n", "later")

    edit(repo, "--", "HEAD")

    assert show(repo, "HEAD:HEAD") == "before\n"
    assert show(repo, "HEAD:other") == "after\n"
    assert (repo / "HEAD").read_text() == "before\n"
    assert "after" in git(repo, "stash", "show", "-p")
    assert git(repo, "log", "-1", "--format=%s").strip() == "later"
