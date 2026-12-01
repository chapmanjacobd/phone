#!/usr/bin/env pytest
"""Integration tests for git-create and the branch-creation shadowing."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
FUNCTIONS = ROOT.parent / ".config" / "fish" / "functions"


def worktree_count(repo) -> int:
    """Return the number of registered worktrees."""
    return sum(
        line.startswith("worktree ")
        for line in repo.output("worktree", "list", "--porcelain").splitlines()
    )


def add_linked_worktree(repo, branch: str) -> Path:
    """Add a second worktree so the repository counts as shared."""
    path = repo.path.parent / f"{repo.path.name}-{branch}"
    repo.run_git("worktree", "add", "-q", "-b", branch, str(path))
    return path


def new_worktree_path(repo, branch: str) -> Path:
    """Return the path git-create uses for a branch in a shared repository."""
    return Path(repo.env["HOME"]) / ".git-worktrees" / repo.path.name / branch


def run_shadow(repo, command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a git command in fish after loading the real wrapper functions."""
    fish = shutil.which("fish")
    if fish is None:
        pytest.skip("fish is not available")

    script = "\n".join(
        (
            f"source {FUNCTIONS / 'git.fish'}",
            f"source {FUNCTIONS / 'git-create.fish'}",
            shlex.join(command),
            "pwd",
        )
    )
    env = repo.env
    env["PATH"] = f"{ROOT}:{env['PATH']}"
    return subprocess.run(
        [fish, "-c", script],
        cwd=repo.path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_create_switches_in_a_single_checkout(git_repo, run_fish) -> None:
    """A repository with only the main checkout keeps git's in-place behaviour."""
    repo = git_repo
    base = repo.commit_file("base.txt", "base\n", "base")

    result = run_fish("git-create", "feature", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert repo.output("branch", "--show-current") == "feature"
    assert repo.rev_parse("feature") == base
    assert worktree_count(repo) == 1


def test_create_adds_a_worktree_when_the_repo_is_shared(git_repo, run_fish) -> None:
    """A repository that already uses worktrees gets a worktree for the branch."""
    repo = git_repo
    base = repo.commit_file("base.txt", "base\n", "base")
    add_linked_worktree(repo, "other")
    expected = new_worktree_path(repo, "feature")

    result = run_fish("git-create", "feature", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"
    assert (expected / "base.txt").read_text() == "base\n"
    assert repo.output("branch", "--show-current") == "main"
    assert repo.rev_parse("feature") == base
    assert worktree_count(repo) == 3


def test_create_starts_at_the_requested_commit(git_repo, run_fish) -> None:
    """An explicit start point is used for the new branch."""
    repo = git_repo
    first = repo.commit_file("base.txt", "base\n", "base")
    repo.commit_file("base.txt", "next\n", "next")
    add_linked_worktree(repo, "other")

    result = run_fish("git-create", "feature", first, cwd=repo.path, env=repo.env)

    expected = new_worktree_path(repo, "feature")
    assert result.returncode == 0, result.stderr
    assert repo.rev_parse("feature") == first
    assert (expected / "base.txt").read_text() == "base\n"


def test_create_starts_from_the_current_worktree_head(git_repo, run_fish) -> None:
    """With no start point, the current worktree's HEAD is the base."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    other = add_linked_worktree(repo, "other")
    (other / "other.txt").write_text("other\n")
    repo.run_git("-C", str(other), "add", "other.txt")
    repo.run_git("-C", str(other), "commit", "-m", "other")
    other_head = repo.output("-C", str(other), "rev-parse", "HEAD")

    result = run_fish("git-create", "feature", cwd=other, env=repo.env)

    expected = new_worktree_path(repo, "feature")
    assert result.returncode == 0, result.stderr
    assert repo.rev_parse("feature") == other_head
    assert (expected / "other.txt").read_text() == "other\n"


def test_create_rejects_an_existing_branch(git_repo, run_fish) -> None:
    """An existing local branch is not silently reused or moved."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    add_linked_worktree(repo, "other")
    repo.run_git("branch", "feature")

    result = run_fish("git-create", "feature", cwd=repo.path, env=repo.env)

    assert result.returncode != 0
    assert "already exists" in result.stderr
    assert worktree_count(repo) == 2


@pytest.mark.parametrize(
    "command",
    [
        ["git", "checkout", "-b", "feature"],
        ["git", "switch", "-c", "feature"],
        ["git", "create", "feature"],
    ],
)
def test_shadow_enters_a_new_worktree(git_repo, command) -> None:
    """Branch creation in a shared repository both creates and enters a worktree."""
    repo = git_repo
    base = repo.commit_file("base.txt", "base\n", "base")
    add_linked_worktree(repo, "other")
    expected = new_worktree_path(repo, "feature")

    result = run_shadow(repo, command)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == str(expected)
    assert repo.rev_parse("feature") == base
    assert worktree_count(repo) == 3


@pytest.mark.parametrize(
    "command",
    [
        ["git", "checkout", "-b", "feature"],
        ["git", "switch", "-c", "feature"],
        ["git", "create", "feature"],
    ],
)
def test_shadow_switches_in_a_single_checkout(git_repo, command) -> None:
    """Branch creation in a single checkout stays in the current directory."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")

    result = run_shadow(repo, command)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == str(repo.path)
    assert repo.output("branch", "--show-current") == "feature"
    assert worktree_count(repo) == 1
