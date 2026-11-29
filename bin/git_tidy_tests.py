#!/usr/bin/env pytest
"""Integration tests for the git-tidy fish wrapper."""

from __future__ import annotations

from pathlib import Path


def branch_exists(repo, name: str) -> bool:
    """Return whether a local branch exists."""
    return (
        repo.run_git(
            "show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False
        ).returncode
        == 0
    )


def create_branches(repo) -> None:
    """Create one merged and one unmerged local branch."""
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "merged")
    repo.commit_file("merged.txt", "merged\n", "merged")
    repo.run_git("checkout", "-q", "main")
    repo.run_git("merge", "--no-ff", "-m", "merge merged", "merged")
    repo.run_git("checkout", "-q", "-b", "unmerged")
    repo.commit_file("unmerged.txt", "unmerged\n", "unmerged")
    repo.run_git("checkout", "-q", "main")


def install_confirm(repo) -> None:
    """Provide the confirm function the script expects in an isolated HOME."""
    functions = Path(repo.env["XDG_CONFIG_HOME"]) / "fish" / "functions"
    functions.mkdir(parents=True)
    (functions / "confirm.fish").write_text(
        "function confirm\n"
        '    read -P "$argv> " response\n'
        "    contains $response y Y yes YES\n"
        "end\n"
    )


def test_merged_branches_are_deleted_and_unmerged_kept(git_repo, run_fish) -> None:
    """Only branches merged into the target are deleted."""
    repo = git_repo
    create_branches(repo)

    result = run_fish(
        "git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env
    )

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "merged")
    assert branch_exists(repo, "unmerged")
    assert "Merge target: main" in result.stdout
    assert "merged" in result.stdout
    assert "Running git gc" in result.stdout
    assert "Fetching" not in result.stdout
    assert repo.output("remote") == ""


def test_dry_run_changes_nothing(git_repo, run_fish) -> None:
    """--dry-run lists work without deleting branches or running maintenance."""
    repo = git_repo
    create_branches(repo)

    result = run_fish(
        "git-tidy", "main", "--dry-run", "--no-fetch", cwd=repo.path, env=repo.env
    )

    assert result.returncode == 0, result.stderr
    assert branch_exists(repo, "merged")
    assert branch_exists(repo, "unmerged")
    assert "dry run: would delete" in result.stdout
    assert "dry run: would prune" in result.stdout
    assert "Running git gc" not in result.stdout
    assert "Fetching" not in result.stdout


def test_no_fetch_works_without_a_remote(git_repo, run_fish) -> None:
    """--no-fetch deletes merged branches even when no remote is configured."""
    repo = git_repo
    create_branches(repo)
    assert repo.output("remote") == ""

    result = run_fish(
        "git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env
    )

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "merged")
    assert "Fetching" not in result.stdout
    assert "Fetching" not in result.stderr


def test_interactive_refusal_keeps_branches(git_repo, run_fish) -> None:
    """Answering no to the confirmation skips deletion."""
    repo = git_repo
    create_branches(repo)
    install_confirm(repo)

    result = run_fish(
        "git-tidy", "main", "--no-fetch", cwd=repo.path, env=repo.env, input="n\n"
    )

    assert result.returncode == 0, result.stderr
    assert branch_exists(repo, "merged")
    assert branch_exists(repo, "unmerged")
    assert "Skipped local branch deletion." in result.stdout


def test_outside_a_work_tree_exits_non_zero(git_repo, run_fish, tmp_path: Path) -> None:
    """Running outside a repository is refused."""
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir(exist_ok=True)

    result = run_fish("git-tidy", "main", "--no-fetch", cwd=outside, env=git_repo.env)

    assert result.returncode == 1
    assert "run this inside a Git worktree" in result.stderr
