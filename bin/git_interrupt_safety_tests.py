#!/usr/bin/env pytest
"""Interrupt-safety behaviour of the small git-* helpers."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

FAKE_CURL = """\
out=""
while [ $# -gt 0 ]; do
    if [ "$1" = "-o" ]; then
        out="$2"
        shift 2
    else
        shift
    fi
done
if [ "${FAKE_CURL_FAIL:-0}" = "1" ]; then
    printf 'partial' > "$out"
    exit 22
fi
printf 'downloaded\\n' > "$out"
"""


def fake_command(repo, tmp_path: Path, name: str, body: str) -> dict[str, str]:
    """Return an environment whose PATH starts with a directory holding *name*."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir(exist_ok=True)
    script = bindir / name
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    env = repo.env
    env["PATH"] = f"{bindir}{os.pathsep}{env['PATH']}"
    return env


def test_ignore_get_keeps_the_old_file_when_the_download_fails(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """A failed or interrupted download must not truncate .gitignore."""
    repo = git_repo
    repo.file(".gitignore").write_text("old\n")

    env = fake_command(repo, tmp_path, "curl", FAKE_CURL)
    env["XDG_CONFIG_HOME"] = fish_env["XDG_CONFIG_HOME"]
    result = run_fish(
        "git-ignore-get", "Python", cwd=repo.path, env=env | {"FAKE_CURL_FAIL": "1"}
    )

    assert result.returncode != 0
    assert repo.file(".gitignore").read_text() == "old\n"
    assert list(repo.path.glob(".gitignore.*")) == []

    result = run_fish("git-ignore-get", "Python", cwd=repo.path, env=env)
    assert result.returncode == 0
    assert repo.file(".gitignore").read_text() == "downloaded\n"
    assert list(repo.path.glob(".gitignore.*")) == []


def test_applyhead_commits_the_patch_and_syncs_the_index(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """The patch becomes HEAD and git status is clean afterwards."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    repo.file("f.txt").write_text("two\n")
    patch = tmp_path.parent / f"{tmp_path.name}-change.patch"
    patch.write_text(repo.run_git("diff").stdout)
    repo.run_git("checkout", "--", "f.txt")

    result = run_fish("git-applyhead", str(patch), cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert repo.output("log", "-1", "--format=%s") == f"Apply patch: {patch.name}"
    assert repo.run_git("show", "HEAD:f.txt").stdout == "two\n"
    assert repo.output("status", "--porcelain") == ""
    assert not (repo.git_dir() / "temp-index").exists()


def test_applyhead_rejects_a_bad_patch_without_touching_the_repo(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """A patch that does not apply leaves HEAD, the index, and the worktree alone."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    bad = tmp_path.parent / f"{tmp_path.name}-bad.patch"
    bad.write_text("not a patch\n")

    result = run_fish("git-applyhead", str(bad), cwd=repo.path, env=fish_env)

    assert result.returncode != 0
    assert repo.output("log", "-1", "--format=%s") == "base"
    assert repo.output("status", "--porcelain") == ""
    assert not (repo.git_dir() / "temp-index").exists()


def test_applyhead_works_from_a_subdirectory(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """The temporary index and the index reset are independent of the cwd."""
    repo = git_repo
    repo.commit_file("sub/f.txt", "one\n", "base")
    repo.file("sub/f.txt").write_text("two\n")
    patch = tmp_path.parent / f"{tmp_path.name}-sub.patch"
    patch.write_text(repo.run_git("diff").stdout)
    repo.run_git("checkout", "--", "sub/f.txt")

    result = run_fish(
        "git-applyhead", str(patch), cwd=repo.path / "sub", env=fish_env
    )

    assert result.returncode == 0, result.stderr
    assert repo.run_git("show", "HEAD:sub/f.txt").stdout == "two\n"
    assert repo.output("status", "--porcelain") == ""


def test_applyhead_keeps_unrelated_staged_changes(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """Committing the patch must not unstage work on other files."""
    repo = git_repo
    repo.commit_file("patched.txt", "one\n", "base")
    repo.commit_file("staged.txt", "one\n", "add staged")
    repo.file("patched.txt").write_text("two\n")
    patch = tmp_path.parent / f"{tmp_path.name}-staged.patch"
    patch.write_text(repo.run_git("diff").stdout)
    repo.run_git("checkout", "--", "patched.txt")
    repo.file("staged.txt").write_text("two\n")
    repo.run_git("add", "staged.txt")

    result = run_fish("git-applyhead", str(patch), cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert repo.run_git("show", "HEAD:patched.txt").stdout == "two\n"
    assert repo.output("diff", "--cached", "--name-only") == "staged.txt"
    assert repo.run_git("diff", "--cached", "--", "staged.txt").stdout != ""


def test_applyhead_reports_a_failed_commit(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """A failed commit-tree is an error, not a silent success."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    repo.file("f.txt").write_text("two\n")
    patch = tmp_path.parent / f"{tmp_path.name}-commit.patch"
    patch.write_text(repo.run_git("diff").stdout)
    repo.run_git("checkout", "--", "f.txt")

    real_git = shutil.which("git")
    env = fake_command(
        repo,
        tmp_path,
        "git",
        f'if [ "$1" = commit-tree ]; then exit 1; fi\nexec {real_git} "$@"\n',
    )
    result = run_fish("git-applyhead", str(patch), cwd=repo.path, env=env)

    assert result.returncode != 0
    assert "could not create the commit" in result.stderr
    assert repo.output("log", "-1", "--format=%s") == "base"
    assert not (repo.git_dir() / "temp-index").exists()



def test_index_reset_rebuilds_the_index_without_leaving_a_backup(
    git_repo, run_fish, fish_env
) -> None:
    """A normal run replaces the index and marks modified files skip-worktree."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    repo.file("f.txt").write_text("two\n")

    result = run_fish("git-index-reset", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert (repo.git_dir() / "index").exists()
    assert not (repo.git_dir() / "index.old").exists()
    assert repo.output("ls-files", "-t", "--", "f.txt").startswith("S ")


def test_index_reset_restores_the_index_when_reset_fails(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """A failing rebuild puts the previous index back instead of leaving none."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    repo.file("f.txt").write_text("two\n")

    real_git = shutil.which("git")
    failing_git = fake_command(
        repo,
        tmp_path,
        "git",
        f'if [ "$1" = reset ]; then exit 1; fi\nexec {real_git} "$@"\n',
    )
    result = run_fish("git-index-reset", cwd=repo.path, env=failing_git)

    assert result.returncode != 0
    assert (repo.git_dir() / "index").exists()
    assert not (repo.git_dir() / "index.old").exists()
    assert repo.output("diff", "--name-only") == "f.txt"


def test_reset_eol_prints_its_recovery_command(git_repo, run_fish, fish_env) -> None:
    """The staged-deletion window is announced with the command that closes it."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")

    result = run_fish("git-reset-eol", "f.txt", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert "git reset -- f.txt" in result.stderr
    assert repo.output("status", "--porcelain") == ""


def test_checkpoint_names_the_stash_it_creates(git_repo, run_fish, fish_env) -> None:
    """The checkpoint stash is findable by name and the index keeps the change."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    repo.file("f.txt").write_text("two\n")

    result = run_fish("git-checkpoint", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert "git stash list" in result.stderr
    entries = repo.stash_entries()
    assert len(entries) == 1
    assert "checkpoint: " in entries[0]
    assert repo.output("diff", "--name-only") == ""
    assert repo.output("diff", "--cached", "--name-only") == "f.txt"


def test_pop_prints_the_command_that_resumes_an_interrupted_reset(
    git_repo, run_fish, fish_env
) -> None:
    """The commit is kept on its own branch and the resume command is shown."""
    repo = git_repo
    repo.commit_file("f.txt", "one\n", "base")
    commit = repo.commit_file("f.txt", "two\n", "second")

    result = run_fish("git-pop", "saved", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert "git reset --keep HEAD^" in result.stderr
    assert repo.rev_parse("saved") == commit
    assert repo.rev_parse("HEAD") == repo.rev_parse("saved^")
    assert repo.file("f.txt").read_text() == "one\n"


@pytest.fixture
def fish_env(git_repo, tmp_path: Path) -> dict[str, str]:
    """Point fish's config outside the repo (it writes config.fish on first run).

    Also provide the interactive helper functions git-untrack calls.
    """
    config = tmp_path.parent / f"{tmp_path.name}-fish-config"
    functions = config / "fish" / "functions"
    functions.mkdir(parents=True)
    (functions / "commit.fish").write_text(
        "function commit\n    git commit -q -m $argv[1]\nend\n"
    )
    (functions / "confirm.fish").write_text("function confirm\n    return 0\nend\n")
    (functions / "added.fish").write_text(
        "function added\n    git diff --cached --name-only\nend\n"
    )
    env = git_repo.env
    env["XDG_CONFIG_HOME"] = str(config)
    return env


def test_untrack_reports_the_stash_used_around_the_pull(
    git_repo, run_fish, fish_env
) -> None:
    """The file is untracked and the stash holding it during the pull is named."""
    repo = git_repo
    repo.commit_file("keep.txt", "keep\n", "base")
    repo.commit_file("untracked.txt", "data\n", "add file")

    result = run_fish("git-untrack", "untracked.txt", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert "working changes are in stash " in result.stderr
    assert repo.output("log", "-1", "--format=%s") == "untrack"
    assert repo.output("ls-files", "--", "untracked.txt") == ""
    assert repo.file("untracked.txt").read_text() == "data\n"
    assert "untracked.txt" in repo.file(".git/info/exclude").read_text()


def test_untrack_leaves_an_unrelated_stash_alone(git_repo, run_fish, fish_env) -> None:
    """A run that stashes nothing must not report or pop an older stash."""
    repo = git_repo
    repo.commit_file("keep.txt", "keep\n", "base")
    repo.commit_file("drop.txt", "data\n", "add drop")
    repo.file("keep.txt").write_text("stashed\n")
    repo.run_git("stash", "push", "-m", "unrelated")
    repo.file("drop.txt").unlink()

    result = run_fish("git-untrack", "drop.txt", cwd=repo.path, env=fish_env)

    assert result.returncode == 0, result.stderr
    assert "working changes are in stash" not in result.stderr
    entries = repo.stash_entries()
    assert len(entries) == 1
    assert "unrelated" in entries[0]
    assert repo.file("keep.txt").read_text() == "keep\n"



def test_rebranch_commits_prints_the_rewind_before_resetting_the_source(
    git_repo, run_fish, fish_env, tmp_path: Path
) -> None:
    """The source tip that a reset discards is named beforehand, with its undo."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "A")
    repo.run_git("checkout", "-q", "-b", "feature")
    moving = repo.commit_file("b.txt", "b\n", "B")
    kept = repo.commit_file("c.txt", "c\n", "C")

    env = fake_command(
        repo,
        tmp_path,
        "fzf",
        "cat >/dev/null\nprintf '%s\\n' \"$FAKE_SELECTION\"\n",
    )
    env["XDG_CONFIG_HOME"] = fish_env["XDG_CONFIG_HOME"]
    env["FAKE_SELECTION"] = f"{moving} B"

    result = run_fish(
        "git-rebranch-commits", cwd=repo.path, env=env, input="moved\ny\n"
    )

    assert result.returncode == 0, result.stderr
    assert f"undo with: git reset --hard {kept}" in result.stderr
    assert repo.output("log", "--format=%s", "moved").splitlines() == ["B", "A"]
    assert repo.output("log", "--format=%s", "feature").splitlines() == ["C", "A"]
    assert repo.rev_parse("moved") == moving
    assert repo.output("rev-parse", "--abbrev-ref", "HEAD") == "moved"
    repo.assert_no_transient_state()
