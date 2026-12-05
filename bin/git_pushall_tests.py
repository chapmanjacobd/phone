#!/usr/bin/env pytest
"""Integration tests for git-pushall."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "git-pushall"


def run_pushall(repo, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git-pushall in *repo* and return the completed process."""
    return subprocess.run(
        [str(SCRIPT), *args],
        cwd=repo.path,
        env=repo.env,
        text=True,
        capture_output=True,
        check=False,
    )


def add_bare_remote(repo, name: str) -> Path:
    """Add a bare repository as a remote and return its path."""
    path = repo.path.parent / f"{repo.path.name}-{name}.git"
    subprocess.run(
        ["git", "init", "--bare", "--quiet", str(path)],
        cwd=repo.path,
        env=repo.env,
        capture_output=True,
        check=True,
    )
    repo.run_git("remote", "add", name, str(path))
    return path


def remote_ref(path: Path, ref: str) -> str:
    """Return the object ID at *ref* in the repository at *path*, or ''."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--verify", ref],
        text=True,
        capture_output=True,
        check=False,
    )
    return result.stdout.strip()


def test_pushes_current_branch_to_every_remote(git_repo) -> None:
    """The default invocation updates the same branch on every remote."""
    first = add_bare_remote(git_repo, "first")
    second = add_bare_remote(git_repo, "second")
    commit = git_repo.commit_file("file.txt", "content\n", "first")

    result = run_pushall(git_repo)

    assert result.returncode == 0, result.stderr
    assert remote_ref(first, "refs/heads/main") == commit
    assert remote_ref(second, "refs/heads/main") == commit


def test_forwards_an_explicit_refspec(git_repo) -> None:
    """Refspecs are passed through instead of the current branch."""
    first = add_bare_remote(git_repo, "first")
    second = add_bare_remote(git_repo, "second")
    git_repo.commit_file("file.txt", "content\n", "first")
    git_repo.run_git("branch", "release")
    release = git_repo.rev_parse("release")

    result = run_pushall(git_repo, "release")

    assert result.returncode == 0, result.stderr
    assert remote_ref(first, "refs/heads/release") == release
    assert remote_ref(second, "refs/heads/release") == release
    assert remote_ref(first, "refs/heads/main") == ""


def test_continues_after_a_remote_fails(git_repo) -> None:
    """A broken remote does not stop the remaining remotes."""
    first = add_bare_remote(git_repo, "first")
    git_repo.run_git("remote", "add", "broken", str(git_repo.path.parent / "missing"))
    second = add_bare_remote(git_repo, "second")
    commit = git_repo.commit_file("file.txt", "content\n", "first")

    result = run_pushall(git_repo)

    assert result.returncode == 1
    assert remote_ref(first, "refs/heads/main") == commit
    assert remote_ref(second, "refs/heads/main") == commit
    assert "failed remotes: broken" in result.stderr


def test_rejects_a_remote_name_as_a_refspec(git_repo) -> None:
    """A remote name cannot be mistaken for the only push target."""
    add_bare_remote(git_repo, "origin")
    git_repo.commit_file("file.txt", "content\n", "first")

    result = run_pushall(git_repo, "origin")

    assert result.returncode == 2
    assert "'origin' is a remote" in result.stderr


def test_requires_a_remote(git_repo) -> None:
    """Running without configured remotes is an error."""
    git_repo.commit_file("file.txt", "content\n", "first")

    result = run_pushall(git_repo)

    assert result.returncode == 1
    assert "no remotes configured" in result.stderr
