#!/usr/bin/env pytest
"""Integration tests for the git-branch-review fish wrapper."""

from __future__ import annotations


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
