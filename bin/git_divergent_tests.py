#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-log-divergent and git-diff-divergent."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import GitRepo

ROOT = Path(__file__).resolve().parent


def run(script: str, repo: GitRepo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a divergent command in *repo*."""
    return subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        cwd=repo.path,
        text=True,
        capture_output=True,
        check=False,
    )


def diverged_repo(git_repo: GitRepo) -> None:
    """Create a repository with conflicting commits on main and side."""
    git_repo.commit_file("f.txt", "base\n", "base")
    git_repo.run_git("checkout", "-q", "-b", "side")
    git_repo.commit_file("f.txt", "side\n", "side change")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.commit_file("f.txt", "main\n", "main change")


def test_log_divergent_lists_both_sides_and_merge_conflict(git_repo: GitRepo) -> None:
    """The log view names each side's commits and reports conflicted paths."""
    diverged_repo(git_repo)

    result = run("git-log-divergent", git_repo, "side")

    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout.startswith("main vs side: 1 ahead, 1 behind\n")
    assert "merge base: " in result.stdout
    assert "Only on side (1):" in result.stdout
    assert "Only on main (1):" in result.stdout
    assert "side change" in result.stdout
    assert "main change" in result.stdout
    assert "\nMerge: side into main conflicts in 1 file(s)\n  f.txt\n" in result.stdout


def test_diff_divergent_shows_patches_from_both_sides(git_repo: GitRepo) -> None:
    """The diff view prints the unique commit patches on each side."""
    diverged_repo(git_repo)

    result = run("git-diff-divergent", git_repo, "side")

    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout.startswith("main vs side: 1 ahead, 1 behind\n\n")
    assert "Only on side (1):" in result.stdout
    assert "Only on main (1):" in result.stdout
    assert "-base\n+side\n" in result.stdout
    assert "-base\n+main\n" in result.stdout


@pytest.mark.parametrize("script", ["git-log-divergent", "git-diff-divergent"])
def test_same_target_is_not_divergent(script: str, git_repo: GitRepo) -> None:
    """Comparing a branch with itself reports nothing divergent."""
    git_repo.commit_file("a.txt", "a\n", "one")

    result = run(script, git_repo, "main")

    assert result.returncode == 0
    assert "main vs main: 0 ahead, 0 behind" in result.stdout
    assert "Nothing divergent." in result.stdout


@pytest.mark.parametrize("script", ["git-log-divergent", "git-diff-divergent"])
def test_unresolvable_target_fails(script: str, git_repo: GitRepo) -> None:
    """An unknown target is a non-fatal lookup error with status 1."""
    git_repo.commit_file("a.txt", "a\n", "one")

    result = run(script, git_repo, "does-not-exist")

    assert result.returncode == 1
    assert "cannot resolve 'does-not-exist' to a commit" in result.stderr


def test_log_divergent_reports_patch_equivalent_commits(git_repo: GitRepo) -> None:
    """Raw ahead/behind counts note commits whose patch is already present."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    main_commit = git_repo.commit_file("a.txt", "same\n", "change")
    git_repo.run_git("branch", "side", base)
    git_repo.run_git("checkout", "-q", "side")
    git_repo.commit_file("b.txt", "b\n", "side-only")
    git_repo.run_git("cherry-pick", main_commit)
    git_repo.run_git("checkout", "-q", "main")

    result = run("git-log-divergent", git_repo, "side")

    assert result.returncode == 0
    assert result.stdout.startswith("main vs side: 0 ahead, 1 behind\n")
    assert (
        "  (1 ahead, 2 behind counting commits whose patch is already "
        "on the other side)" in result.stdout
    )
    assert "Only on side (1):" in result.stdout
    assert "Only on main: none" in result.stdout
    assert "Merge: side into main is clean, no conflicts" in result.stdout
