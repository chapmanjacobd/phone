#!/usr/bin/env pytest
"""Integration tests for the git-rebranch fish wrapper."""

from __future__ import annotations


def create_stack(repo):
    """Create main, stacked branches a and b, and current branch c."""
    main = repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "a")
    a = repo.commit_file("a.txt", "a\n", "a")
    repo.run_git("checkout", "-q", "-b", "b")
    b = repo.commit_file("b.txt", "b\n", "b")
    repo.run_git("checkout", "-q", "-b", "c")
    c = repo.commit_file("c.txt", "c\n", "c")
    return main, a, b, c


def test_stacked_branches_are_rebased_and_pointers_preserved(
    git_repo, run_fish
) -> None:
    """The current branch is flattened onto main while the stacks stay put."""
    repo = git_repo
    main, a, b, c = create_stack(repo)

    result = run_fish("git-rebranch", cwd=repo.path, env=repo.env, input="y\n")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse("a") == a
    assert repo.rev_parse("b") == b
    assert repo.rev_parse("c") != c
    assert (
        repo.run_git("merge-base", "--is-ancestor", "main", "c", check=False).returncode
        == 0
    )
    assert repo.output("log", "--format=%s", "main..c").splitlines() == ["c"]
    assert repo.file("c.txt").exists()
    assert not repo.file("a.txt").exists()
    assert not repo.file("b.txt").exists()
    assert "sits on 2 stacked branch" in result.stdout
    assert "plan: git rebase --onto main b c" in result.stdout
    assert repo.rev_parse("main") == main


def test_dry_run_changes_nothing(git_repo, run_fish) -> None:
    """--dry-run prints the plan without prompting or rebasing."""
    repo = git_repo
    main, a, b, c = create_stack(repo)

    result = run_fish("git-rebranch", "--dry-run", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse("main") == main
    assert repo.rev_parse("a") == a
    assert repo.rev_parse("b") == b
    assert repo.rev_parse("c") == c
    assert repo.file("a.txt").exists()
    assert repo.file("b.txt").exists()
    assert "dry run; nothing executed" in result.stdout


def test_unknown_option_exits_non_zero(git_repo, run_fish) -> None:
    """An unknown option is rejected."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")

    result = run_fish("git-rebranch", "--bogus", cwd=repo.path, env=repo.env)

    assert result.returncode == 2
    assert "unknown option: --bogus" in result.stderr


def test_unknown_branch_exits_non_zero(git_repo, run_fish) -> None:
    """A branch that does not exist is rejected."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")

    result = run_fish("git-rebranch", "does-not-exist", cwd=repo.path, env=repo.env)

    assert result.returncode == 1
    assert "no such local branch: does-not-exist" in result.stderr


def test_no_stacked_branches_exits_zero(git_repo, run_fish) -> None:
    """A branch already on main reports that nothing is stacked."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")

    result = run_fish("git-rebranch", cwd=repo.path, env=repo.env)

    assert result.returncode == 0
    assert "no stacked branches: main is already on main" in result.stdout
