#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-merge-stats."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-merge-stats")
HEADER = "% of Total Merges               Author  # of Merges  % of Commits"


def run(repo: GitRepo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git-merge-stats in *repo*."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo.path,
        text=True,
        capture_output=True,
        check=False,
    )


def test_no_merges_prints_header_and_message(git_repo: GitRepo) -> None:
    """A repository without merge commits reports that none were found."""
    git_repo.commit_file("a.txt", "a\n", "initial")

    result = run(git_repo)

    assert result.returncode == 0
    assert result.stdout == f"{HEADER}\nNo merges found.\n"
    assert result.stderr == ""


def test_arguments_are_rejected(git_repo: GitRepo) -> None:
    """The command takes no arguments."""
    result = run(git_repo, "HEAD")

    assert result.returncode == 1
    assert result.stdout == "Usage: git merge-stats\n"


def test_merge_counts_and_percentages(git_repo: GitRepo, monkeypatch) -> None:
    """Count merges and author commits, truncating percentages like bc."""

    def use_author(name: str) -> None:
        monkeypatch.setenv("GIT_AUTHOR_NAME", name)
        monkeypatch.setenv("GIT_AUTHOR_EMAIL", "author@example.com")

    use_author("Alice A")
    git_repo.commit_file("base.txt", "base\n", "base")

    def merge_feature(branch: str, author: str) -> None:
        use_author(author)
        git_repo.run_git("checkout", "-q", "-b", branch)
        git_repo.commit_file(f"{branch}.txt", f"{branch}\n", branch)
        git_repo.run_git("checkout", "-q", "main")
        git_repo.run_git("merge", "--no-ff", "-q", "-m", branch, branch)

    for index in range(3):
        merge_feature(f"alice-{index}", "Alice A")
    merge_feature("bob", "Bob B")

    result = run(git_repo)

    assert result.returncode == 0
    expected = (
        f"{HEADER}\n"
        "            75.00              Alice A            3         42.85\n"
        "            25.00                Bob B            1         50.00\n"
    )
    assert result.stdout == expected
    assert result.stderr == ""
