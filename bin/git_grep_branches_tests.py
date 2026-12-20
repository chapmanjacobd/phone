#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-grep-branches."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-grep-branches")


def run(repo: GitRepo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git-grep-branches in *repo*."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo.path,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.fixture
def branches_repo(git_repo: GitRepo) -> GitRepo:
    """Create main, a local feature branch, a remote ref, and a tag."""
    initial = git_repo.commit_file("file", "needle\n", "initial")
    git_repo.commit_file("file", "other\n", "remove")
    git_repo.run_git("branch", "feature", initial)
    git_repo.run_git("update-ref", "refs/remotes/origin/remote-only", initial)
    git_repo.run_git("tag", "v1", initial)
    return git_repo


def test_searches_branch_tips_by_default(branches_repo: GitRepo) -> None:
    """Default search covers local and remote refs but not tags."""
    result = run(branches_repo, "needle")

    assert result.returncode == 0
    assert "refs/heads/feature:file:needle" in result.stdout
    assert "refs/remotes/origin/remote-only:file:needle" in result.stdout
    assert "refs/tags/v1" not in result.stdout


@pytest.mark.parametrize(
    ("args", "expected", "absent"),
    [
        (("--local", "--count"), "refs/heads/feature 1", "refs/remotes/"),
        (("--remote", "--count"), "refs/remotes/origin/remote-only 1", "refs/heads/"),
        (("--tags", "--count"), "refs/tags/v1 1", None),
        (("--count",), "refs/heads/feature 1", "refs/tags/v1"),
    ],
)
def test_ref_selection_and_count(
    branches_repo: GitRepo,
    args: tuple[str, ...],
    expected: str,
    absent: str | None,
) -> None:
    """--local, --remote, --tags, and --count select refs and summarize."""
    result = run(branches_repo, *args, "needle")

    assert expected in result.stdout
    if absent is not None:
        assert absent not in result.stdout


def test_history_searches_each_reachable_commit(branches_repo: GitRepo) -> None:
    """--history reports commit-qualified matches and counts."""
    result = run(branches_repo, "--history", "needle")
    count = run(branches_repo, "--history", "--count", "needle")

    assert result.returncode == 0
    assert "refs/heads/main " in result.stdout
    assert ":file:needle" in result.stdout
    assert count.returncode == 0
    assert "refs/heads/main 1" in count.stdout


def test_requires_pattern_and_repository(
    git_repo: GitRepo, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Missing patterns and non-repositories are usage errors."""
    missing = run(git_repo)
    outside_dir = tmp_path_factory.mktemp("outside")
    outside = subprocess.run(
        [sys.executable, str(SCRIPT), "needle"],
        cwd=outside_dir,
        text=True,
        capture_output=True,
        check=False,
    )

    assert missing.returncode == 2
    assert "a search pattern is required" in missing.stderr
    assert outside.returncode == 2
    assert "not inside a Git repository" in outside.stderr
