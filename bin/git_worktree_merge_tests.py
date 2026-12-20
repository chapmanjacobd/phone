#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-worktree-merge."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-worktree-merge")


def run(
    repo: GitRepo,
    *args: str,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run git-worktree-merge in *repo* or *cwd*."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd or repo.path,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.fixture
def linked_worktree(git_repo: GitRepo) -> Iterator[tuple[GitRepo, Path]]:
    """Create a linked feature worktree and remove it afterwards."""
    git_repo.commit_file("base.txt", "base\n", "base")
    path = git_repo.path.parent / f"{git_repo.path.name}-wt"
    git_repo.run_git("worktree", "add", "-q", "-b", "feature", str(path), "main")
    try:
        yield git_repo, path
    finally:
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)


def test_merges_named_worktree_and_deletes_branch(
    linked_worktree: tuple[GitRepo, Path],
) -> None:
    """A named target merges its branch into the main checkout."""
    repo, path = linked_worktree
    (path / "feature.txt").write_text("feature\n")
    subprocess.run(["git", "-C", str(path), "add", "feature.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-q", "-m", "feature"], check=True
    )

    result = run(repo, "feature")

    assert result.returncode == 0
    assert result.stdout == f"{repo.path}\n"
    assert "Fast-forward" in result.stderr
    assert repo.output("branch", "--list", "feature") == ""
    assert repo.output("log", "-1", "--format=%s") == "feature"
    assert not path.exists()


def test_run_inside_worktree_commits_merges_and_returns_repo(
    linked_worktree: tuple[GitRepo, Path],
) -> None:
    """Running inside a worktree commits its changes before merging."""
    repo, path = linked_worktree
    (path / "new.txt").write_text("new\n")

    result = run(repo, cwd=path)

    assert result.returncode == 0
    assert result.stdout == f"{repo.path}\n"
    assert "Complete work on feature" in result.stderr
    assert repo.output("log", "-1", "--format=%s") == "Complete work on feature"
    assert (repo.path / "new.txt").read_text() == "new\n"
    assert repo.output("branch", "--list", "feature") == ""
    assert not path.exists()


def test_unknown_target_leaves_worktree(
    linked_worktree: tuple[GitRepo, Path],
) -> None:
    """An unmatched target is reported and nothing is removed."""
    repo, path = linked_worktree

    result = run(repo, "missing")

    assert result.returncode == 1
    assert "no matching worktree: missing" in result.stderr
    assert path.exists()
    assert "feature" in repo.output("branch", "--list", "feature")


def test_no_linked_worktrees_is_an_error(git_repo: GitRepo) -> None:
    """With no linked worktrees there is nothing to merge."""
    git_repo.commit_file("a.txt", "a\n", "one")

    result = run(git_repo)

    assert result.returncode == 1
    assert "no linked worktrees to merge" in result.stderr
    assert result.stdout == ""
