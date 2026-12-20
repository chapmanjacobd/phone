#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-filesize-diff."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-filesize-diff")


def run(repo: GitRepo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git-filesize-diff in *repo*."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo.path,
        text=True,
        capture_output=True,
        check=False,
    )


def test_reports_sizes_and_total_between_commits(git_repo: GitRepo) -> None:
    """Modified, added, and deleted paths report signed size deltas."""
    old = git_repo.commit_file("a.txt", "abc\n", "one")
    git_repo.commit_file("m.txt", "1234567890", "two")
    old = git_repo.rev_parse()
    git_repo.commit_file("a.txt", "abcdef\n", "three")
    git_repo.commit_file("m.txt", "12", "four")
    git_repo.commit_file("n.txt", "new", "five")
    new = git_repo.rev_parse()

    result = run(git_repo, old, new)

    assert result.returncode == 0
    assert result.stdout == "3\ta.txt\n-8\tm.txt\n3\tn.txt\ntotal -2\n"
    assert result.stderr == ""


def test_deleted_file_has_negative_size(git_repo: GitRepo) -> None:
    """A deletion subtracts the old blob size from the total."""
    old = git_repo.commit_file("gone.txt", "gone\n", "one")
    git_repo.run_git("rm", "-q", "--", "gone.txt")
    git_repo.run_git("commit", "-q", "-m", "two")
    new = git_repo.rev_parse()

    result = run(git_repo, old, new)

    assert result.returncode == 0
    assert result.stdout == "-5\tgone.txt\ntotal -5\n"


def test_cached_compares_index_with_commit(git_repo: GitRepo) -> None:
    """--cached reports staged files against the named commit."""
    head = git_repo.commit_file("a.txt", "a\n", "one")
    git_repo.file("c.txt").write_text("data")
    git_repo.run_git("add", "--", "c.txt")

    result = run(git_repo, "--cached", head)

    assert result.returncode == 0
    assert result.stdout == "4\tc.txt\ntotal 4\n"


def test_no_arguments_prints_usage(git_repo: GitRepo) -> None:
    """Running without arguments is a usage error."""
    result = run(git_repo)

    assert result.returncode == 1
    assert "usage: git filesize-diff" in result.stderr
    assert result.stdout == ""
