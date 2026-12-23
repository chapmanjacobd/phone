#!/usr/bin/env pytest
"""Integration tests for the git-tidy fish wrapper."""

from __future__ import annotations

import time
from pathlib import Path


def branch_exists(repo, name: str) -> bool:
    """Return whether a local branch exists."""
    return repo.run_git("show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False).returncode == 0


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
        "function confirm\n" '    read -P "$argv> " response\n' "    contains $response y Y yes YES\n" "end\n"
    )


def test_merged_branches_are_deleted_and_unmerged_kept(git_repo, run_fish) -> None:
    """Only branches merged into the target are deleted."""
    repo = git_repo
    create_branches(repo)

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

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

    result = run_fish("git-tidy", "main", "--dry-run", "--no-fetch", cwd=repo.path, env=repo.env)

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

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "merged")
    assert "Fetching" not in result.stdout
    assert "Fetching" not in result.stderr


def test_interactive_refusal_keeps_branches(git_repo, run_fish) -> None:
    """Answering no to the confirmation skips deletion."""
    repo = git_repo
    create_branches(repo)
    install_confirm(repo)

    result = run_fish("git-tidy", "main", "--no-fetch", cwd=repo.path, env=repo.env, input="n\n")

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


def test_squash_merged_branch_is_deleted(git_repo, run_fish) -> None:
    """A branch whose content was squash-merged is safely deleted."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "squashed")
    repo.commit_file("feature.txt", "feature\n", "feature")
    repo.run_git("checkout", "-q", "main")
    repo.run_git("merge", "--squash", "squashed")
    repo.run_git("commit", "-m", "squashed feature")
    repo.run_git("checkout", "-q", "-b", "kept")
    repo.commit_file("kept.txt", "kept\n", "kept")
    repo.run_git("checkout", "-q", "main")
    assert repo.run_git("merge-base", "--is-ancestor", "squashed", "main", check=False).returncode != 0

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "squashed")
    assert branch_exists(repo, "kept")


def test_branch_matching_an_older_target_tree_is_deleted(git_repo, run_fish) -> None:
    """A branch snapshot that appears earlier in target history is deleted."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "old-snapshot")
    repo.commit_file("feature.txt", "feature\n", "old feature")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("feature.txt", "feature\n", "rewritten feature")
    repo.commit_file("later.txt", "later\n", "later work")
    assert repo.run_git("merge-base", "--is-ancestor", "old-snapshot", "main", check=False).returncode != 0

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "old-snapshot")


def test_cherry_picked_branch_is_deleted(git_repo, run_fish) -> None:
    """A branch whose commits were cherry-picked into target is deleted."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "picked")
    repo.commit_file("change.txt", "change\n", "change")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("other.txt", "other\n", "other")
    repo.run_git("cherry-pick", "picked")
    assert repo.run_git("merge-base", "--is-ancestor", "picked", "main", check=False).returncode != 0

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "picked")


def test_ancestor_of_integrated_branch_is_deleted(git_repo, run_fish) -> None:
    """An old-lineage ancestor of an integrated branch is also deleted."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "integrated-descendant")
    first = repo.commit_file("first.txt", "one\n", "step one")
    repo.commit_file("second.txt", "two\n", "step two")
    repo.run_git("branch", "old-ancestor", first)
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("first.txt", "one\n", "rewritten step one")
    repo.commit_file("second.txt", "two\n", "rewritten step two")
    assert repo.run_git("merge-base", "--is-ancestor", "old-ancestor", "main", check=False).returncode != 0
    assert repo.run_git("merge-base", "--is-ancestor", "integrated-descendant", "main", check=False).returncode != 0

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert not branch_exists(repo, "integrated-descendant")
    assert not branch_exists(repo, "old-ancestor")


def test_worktree_branch_equivalent_to_target_is_kept(git_repo, run_fish, tmp_path: Path) -> None:
    """An integrated branch checked out in a worktree is never deleted."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "checked-out")
    repo.commit_file("feature.txt", "feature\n", "feature")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("feature.txt", "feature\n", "rewritten feature")
    worktree = tmp_path.parent / f"{tmp_path.name}-worktree"
    repo.run_git("worktree", "add", "-q", str(worktree), "checked-out")

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert branch_exists(repo, "checked-out")


def create_imerge_state(repo, name: str, commit: str, *, scratch: bool = False) -> None:
    """Create the refs that git-imerge uses for one merge state."""
    blob = repo.run_git("hash-object", "-w", "--stdin", input="{}\n").stdout.strip()
    repo.run_git("update-ref", f"refs/imerge/{name}/state", blob)
    repo.run_git("update-ref", f"refs/imerge/{name}/auto/1-1", commit)
    if scratch:
        repo.run_git("update-ref", f"refs/heads/imerge/{name}", commit)


def imerge_refs(repo) -> list[str]:
    """Return all refs written by git-imerge."""
    return repo.output("for-each-ref", "--format=%(refname)", "refs/imerge").splitlines()


def test_old_imerge_state_is_removed_with_its_scratch_branch(git_repo, run_fish) -> None:
    """Old imerge refs and the scratch branch are deleted together."""
    repo = git_repo
    commit = repo.commit_file("base.txt", "base\n", "base")
    create_imerge_state(repo, "old-merge", commit, scratch=True)

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert imerge_refs(repo) == []
    assert not branch_exists(repo, "imerge/old-merge")
    assert "Old imerge states" in result.stdout
    assert "old-merge" in result.stdout


def test_old_imerge_state_with_nested_name_is_removed(git_repo, run_fish) -> None:
    """Imerge names containing slashes are grouped and removed correctly."""
    repo = git_repo
    commit = repo.commit_file("base.txt", "base\n", "base")
    create_imerge_state(repo, "topic/old-merge", commit)

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert imerge_refs(repo) == []


def test_fresh_imerge_state_is_kept(git_repo, run_fish, monkeypatch) -> None:
    """Imerge state newer than the threshold is left alone."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    now = str(int(time.time()))
    monkeypatch.setenv("GIT_AUTHOR_DATE", f"{now} +0000")
    monkeypatch.setenv("GIT_COMMITTER_DATE", f"{now} +0000")
    fresh = repo.commit_file("fresh.txt", "fresh\n", "fresh")
    create_imerge_state(repo, "fresh-merge", fresh)

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert "refs/imerge/fresh-merge/state" in imerge_refs(repo)
    assert "fresh-merge" not in result.stdout


def test_dry_run_keeps_old_imerge_state(git_repo, run_fish) -> None:
    """--dry-run reports old imerge state without deleting it."""
    repo = git_repo
    commit = repo.commit_file("base.txt", "base\n", "base")
    create_imerge_state(repo, "old-merge", commit)

    result = run_fish("git-tidy", "main", "--dry-run", "--no-fetch", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert "dry run: would delete the old imerge states above" in result.stdout
    assert "refs/imerge/old-merge/state" in imerge_refs(repo)


def test_checked_out_imerge_scratch_branch_is_kept(git_repo, run_fish, tmp_path: Path) -> None:
    """Old imerge state is kept while its scratch branch is checked out."""
    repo = git_repo
    commit = repo.commit_file("base.txt", "base\n", "base")
    create_imerge_state(repo, "active-merge", commit, scratch=True)
    worktree = tmp_path.parent / f"{tmp_path.name}-imerge-worktree"
    repo.run_git("worktree", "add", "-q", str(worktree), "imerge/active-merge")

    result = run_fish("git-tidy", "main", "--no-fetch", "-y", cwd=repo.path, env=repo.env)

    assert result.returncode == 0, result.stderr
    assert "refs/imerge/active-merge/state" in imerge_refs(repo)
    assert branch_exists(repo, "imerge/active-merge")
