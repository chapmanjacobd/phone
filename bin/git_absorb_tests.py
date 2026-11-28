#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for git-absorb."""

from __future__ import annotations

import doctest
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

_SCRIPT = Path(__file__).with_name("git-absorb")
_LOADER = importlib.machinery.SourceFileLoader("git_absorb", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_absorb", _LOADER)
assert _SPEC is not None
ga = importlib.util.module_from_spec(_SPEC)
sys.modules["git_absorb"] = ga
_LOADER.exec_module(ga)


def run_git(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run git in *repo* and return the completed process."""
    merged = os.environ.copy()
    if env is not None:
        merged.update(env)
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        env=merged,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{result.stderr}")
    return result


def rev_parse(repo: Path, revision: str) -> str:
    """Resolve *revision* to a full commit SHA."""
    return run_git(repo, "rev-parse", revision).stdout.strip()


def commit(
    repo: Path,
    message: str,
    *,
    author: tuple[str, str] | None = None,
    date: str | None = None,
    content: str | None = None,
    filename: str | None = None,
    empty: bool = False,
) -> str:
    """Create a commit and return its SHA."""
    if not empty:
        if filename is None:
            index = 0
            while (repo / f"file-{index}.txt").exists():
                index += 1
            filename = f"file-{index}.txt"
        path = repo / filename
        path.write_text(content if content is not None else message)
        run_git(repo, "add", path.name)

    args = ["commit"]
    if empty:
        args.append("--allow-empty")
    args.extend(["-m", message])

    env: dict[str, str] = {}
    if author is not None:
        env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"] = author
        env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"] = author
    if date is not None:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date

    run_git(repo, *args, env=env)
    return rev_parse(repo, "HEAD")


def metadata(repo: Path, revision: str) -> tuple[str, str, str, str]:
    """Return the author name, email, date, and message of *revision*."""
    output = run_git(
        repo,
        "show",
        "-s",
        "--format=%an%x00%ae%x00%aI%x00%B",
        revision,
    ).stdout
    name, email, date, message = output.split("\x00", 3)
    return name, email, date, message.rstrip("\n")


def backup_refs(repo: Path) -> list[str]:
    """Return backup branch names created by git-absorb."""
    output = run_git(
        repo,
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads/backup/absorb-*",
    ).stdout
    return output.split()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a clean repository with a deterministic identity."""
    monkeypatch.chdir(tmp_path)
    run_git(tmp_path, "init", "-q", "-b", "main")
    run_git(tmp_path, "config", "user.name", "Test User")
    run_git(tmp_path, "config", "user.email", "test@example.com")
    return tmp_path


def test_doctests() -> None:
    """The module's docstring examples pass."""
    failures, _ = doctest.testmod(ga)
    assert failures == 0


def test_absorb_direct_parent_preserves_target_metadata(repo: Path) -> None:
    """The absorbed commit keeps the target's tree, message, and author."""
    base = commit(repo, "base", content="base")
    source = commit(repo, "middle", content="middle")
    target = commit(
        repo,
        "target",
        content="target",
        author=("Alice", "alice@example.com"),
        date="1700000000 +0000",
    )
    expected = metadata(repo, target)

    assert ga.main([source, target, "--yes"]) == 0

    head = rev_parse(repo, "HEAD")
    assert head != target
    assert rev_parse(repo, "HEAD^") == base
    assert run_git(repo, "diff", "--quiet", target, head, check=False).returncode == 0
    assert metadata(repo, head) == expected
    assert run_git(repo, "log", "--format=%s", "--reverse").stdout.splitlines() == [
        "base",
        "target",
    ]

    refs = backup_refs(repo)
    assert len(refs) == 1
    assert rev_parse(repo, refs[0]) == target


def test_multiline_message_and_author_are_preserved(repo: Path) -> None:
    """Multi-line commit messages survive the rewrite."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(
        repo,
        "target subject\n\nBody line 1\nBody line 2",
        author=("A U Thor", "author@example.com"),
        date="1700000000 +0000",
    )
    expected = metadata(repo, target)

    assert ga.main([source, target, "--yes"]) == 0
    assert metadata(repo, rev_parse(repo, "HEAD")) == expected


def test_dry_run_leaves_history_alone(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--dry-run prints a plan and changes nothing."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")

    assert ga.main([source, target, "--dry-run"]) == 0

    assert rev_parse(repo, "HEAD") == target
    assert backup_refs(repo) == []
    assert "Absorb" in capsys.readouterr().out


def test_target_must_be_head(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A target that is not HEAD is refused."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    later = commit(repo, "later")

    assert ga.main([source, target, "--yes"]) == 1

    assert "HEAD" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == later


def test_source_must_be_an_ancestor(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A source outside the target's history is refused."""
    base = commit(repo, "base")
    commit(repo, "main")
    run_git(repo, "checkout", "-q", "-b", "side", base)
    side = commit(repo, "side")
    run_git(repo, "checkout", "-q", "main")
    target = commit(repo, "target")

    assert ga.main([side, target, "--yes"]) == 1

    assert "ancestor" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == target


def test_source_and_target_must_differ(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse to absorb a commit into itself."""
    commit(repo, "base")
    target = commit(repo, "target")

    assert ga.main([target, target, "--yes"]) == 1

    assert "same" in capsys.readouterr().err


def test_dirty_worktree_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Staged or unstaged changes are not folded into the rewrite."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    (repo / "file-0.txt").write_text("changed")

    assert ga.main([source, target, "--yes"]) == 1

    assert "worktree" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == target


def test_untracked_files_do_not_block(repo: Path) -> None:
    """Untracked files are left alone and do not block the rewrite."""
    base = commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    (repo / "untracked.txt").write_text("not part of any commit")

    assert ga.main([source, target, "--yes"]) == 0
    assert rev_parse(repo, "HEAD^") == base


def test_non_adjacent_requires_include_between(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A range needs an explicit --include-between."""
    base = commit(repo, "base")
    source = commit(repo, "source")
    commit(repo, "between")
    target = commit(repo, "target")

    assert ga.main([source, target, "--yes"]) == 1
    assert "include-between" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == target

    assert ga.main([source, target, "--include-between", "--yes"]) == 0
    assert rev_parse(repo, "HEAD^") == base
    assert run_git(repo, "log", "--format=%s", "--reverse").stdout.splitlines() == [
        "base",
        "target",
    ]


def test_merge_target_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rewriting a merge commit is refused."""
    base = commit(repo, "base")
    main = commit(repo, "main")
    run_git(repo, "checkout", "-q", "-b", "feature", base)
    commit(repo, "feature", filename="feature.txt")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "--no-ff", "-m", "merge feature", "feature")
    merge = rev_parse(repo, "HEAD")

    assert ga.main([main, merge, "--yes"]) == 1

    assert "merge" in capsys.readouterr().err.lower()
    assert rev_parse(repo, "HEAD") == merge


def test_side_branch_source_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A commit merged from a side branch is not on the first-parent chain."""
    base = commit(repo, "base")
    commit(repo, "main")
    run_git(repo, "checkout", "-q", "-b", "feature", base)
    side = commit(repo, "feature", filename="feature.txt")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "--no-ff", "-m", "merge feature", "feature")
    target = commit(repo, "after merge")

    assert ga.main([side, target, "--yes"]) == 1

    assert "first-parent" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == target


def test_no_backup_skips_the_backup_branch(repo: Path) -> None:
    """--no-backup performs the rewrite without creating a branch."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")

    assert ga.main([source, target, "--yes", "--no-backup"]) == 0

    assert backup_refs(repo) == []


def test_verbose_logs_git_commands(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--verbose reports the git commands used."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")

    assert ga.main([source, target, "--dry-run", "--verbose"]) == 0

    assert "git cat-file commit" in capsys.readouterr().err


@settings(max_examples=20, deadline=None)
@given(
    st.text(
        alphabet=st.characters(blacklist_characters="\x00"),
        min_size=0,
        max_size=200,
    )
)
def test_parse_raw_commit_preserves_message(message: str) -> None:
    """The raw commit parser keeps the message bytes exactly."""
    raw = (
        f"tree {'a' * 40}\n"
        f"parent {'b' * 40}\n"
        "author Alice <alice@example.com> 1700000000 +0000\n"
        "committer Bob <bob@example.com> 1700000001 +0000\n"
        f"\n{message}"
    )
    parsed = ga.parse_raw_commit(raw)
    assert parsed.message == message
