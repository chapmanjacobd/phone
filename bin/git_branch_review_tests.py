#!/usr/bin/env pytest
"""Integration tests for the git-branch-review fish wrapper."""

from __future__ import annotations

import shutil
from pathlib import Path


def branch_exists(repo, name: str) -> bool:
    """Return whether a local branch exists."""
    return (
        repo.run_git(
            "show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False
        ).returncode
        == 0
    )


def test_dry_run_prints_readable_table(git_repo, run_fish) -> None:
    """--dry-run shows labelled, aligned columns without raw tabs."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "unmerged")
    repo.commit_file("branch.txt", "branch\n", "branch work")
    repo.run_git("checkout", "-q", "main")

    result = run_fish(
        "git-branch-review", "--dry-run", "main", cwd=repo.path, env=repo.env
    )

    assert result.returncode == 0, result.stderr
    assert "not merged into main" in result.stdout
    assert "AHEAD" in result.stdout
    assert "BEHIND" in result.stdout
    assert "STATUS" in result.stdout
    assert "SUBJECT" in result.stdout
    assert "unmerged" in result.stdout
    assert "available  branch work" in result.stdout
    assert "\t" not in result.stdout


def test_merge_action_updates_current_branch(git_repo, run_fish) -> None:
    """m merges a reviewable branch into the checked-out branch."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "unmerged")
    topic = repo.commit_file("branch.txt", "branch\n", "branch work")
    repo.run_git("checkout", "-q", "main")

    result = run_fish(
        "git-branch-review", "main", cwd=repo.path, env=repo.env, input="m\n"
    )

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == topic
    assert branch_exists(repo, "unmerged")
    assert "Merged unmerged" in result.stdout


def test_merge_action_allows_a_merge_commit(git_repo, run_fish) -> None:
    """m uses a normal merge when the branches have diverged."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "unmerged")
    repo.commit_file("branch.txt", "branch\n", "branch work")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("main.txt", "main\n", "main work")

    result = run_fish(
        "git-branch-review", "main", cwd=repo.path, env=repo.env, input="m\n"
    )

    assert result.returncode == 0, result.stderr
    assert len(repo.output("rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    assert branch_exists(repo, "unmerged")
    assert "Merged unmerged" in result.stdout


def test_pager_failure_does_not_skip_action_prompt(
    git_repo, run_fish, tmp_path: Path
) -> None:
    """A non-zero diff/pager status still leaves the user an action choice."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "unmerged")
    repo.commit_file("branch.txt", "branch\n", "branch work")
    repo.run_git("checkout", "-q", "main")

    real_git = shutil.which("git")
    assert real_git is not None
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_git = fake_bin / "git"
    fake_git.write_text(
        f"""#!/bin/sh
if test "$1" = diff
    then
        "{real_git}" "$@"
        exit 1
fi
exec "{real_git}" "$@"
"""
    )
    fake_git.chmod(0o755)
    env = repo.env | {"PATH": f"{fake_bin}:{repo.env['PATH']}"}

    result = run_fish(
        "git-branch-review", "main", cwd=repo.path, env=env, input="s\n"
    )

    assert result.returncode == 0, result.stderr
    assert "[d]elete" in result.stdout
    assert branch_exists(repo, "unmerged")
