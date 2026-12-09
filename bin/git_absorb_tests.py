#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-absorb."""

from __future__ import annotations

import doctest
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

hypothesis = pytest.importorskip("hypothesis")
given = hypothesis.given
settings = hypothesis.settings
st = pytest.importorskip("hypothesis.strategies")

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
    committer: tuple[str, str] | None = None,
    committer_date: str | None = None,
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
    if committer is not None:
        env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"] = committer
    if date is not None:
        env["GIT_AUTHOR_DATE"] = date
    if committer_date is not None:
        env["GIT_COMMITTER_DATE"] = committer_date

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


def committer_metadata(repo: Path, revision: str) -> tuple[str, str, str]:
    """Return the committer name, email, and date of *revision*."""
    output = run_git(
        repo,
        "show",
        "-s",
        "--format=%cn%x00%ce%x00%cI",
        revision,
    ).stdout
    name, email, date = output.rstrip("\n").split("\x00", 2)
    return name, email, date


def backup_refs(repo: Path) -> list[str]:
    """Return backup branch names created by git-absorb."""
    output = run_git(
        repo,
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads/backup/absorb-*",
    ).stdout
    return output.split()


class _Terminal(io.StringIO):
    """A stdin stand-in that reports itself as a terminal."""

    def isatty(self) -> bool:
        """Pretend to be an interactive terminal."""
        return True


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


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        (None, None, ga.Endpoints("HEAD^", "HEAD", False)),
        ("HEAD^", None, ga.Endpoints("HEAD^", "HEAD", False)),
        ("a..b", None, ga.Endpoints("a", "b", True)),
        ("a", "b", ga.Endpoints("a", "b", False)),
    ],
)
def test_parse_endpoints_accepts_forms(
    source: str | None,
    target: str | None,
    expected: ga.Endpoints,
) -> None:
    """The positional arguments become the expected endpoints."""
    assert ga.parse_endpoints(source, target) == expected


@pytest.mark.parametrize(
    ("source", "target", "match"),
    [
        (None, "HEAD", "requires SOURCE"),
        ("a...b", None, "symmetric"),
        ("a..b", "c", "either"),
        ("a", "b..c", "either"),
        ("a..", None, "invalid range"),
        ("..b", None, "invalid range"),
    ],
)
def test_parse_endpoints_rejects_invalid_forms(
    source: str | None,
    target: str | None,
    match: str,
) -> None:
    """Ambiguous or malformed arguments are refused."""
    with pytest.raises(ga.AbsorbError, match=match):
        ga.parse_endpoints(source, target)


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


def test_build_plan_leaves_history_alone(repo: Path) -> None:
    """Planning reads history without creating refs or commits."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")

    plan = ga.build_plan(source, target, no_backup=False)

    assert plan.collapse.metadata.sha == target
    assert plan.backup.startswith(ga.BACKUP_PREFIX)
    assert rev_parse(repo, "HEAD") == target
    assert backup_refs(repo) == []


def test_apply_plan_rolls_back_when_verification_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A post-move verification failure restores the original HEAD."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    plan = ga.build_plan(source, target, no_backup=True)

    def fail_verification(new_head: str, tree: str) -> None:
        raise ga.AbsorbError("verification failed")

    monkeypatch.setattr(ga, "verify_head", fail_verification)

    with pytest.raises(ga.AbsorbError, match="verification failed"):
        ga.apply_plan(plan)

    assert rev_parse(repo, "HEAD") == target


def test_target_below_head_replays_later_commits(repo: Path) -> None:
    """A target below HEAD replays the commits above it unchanged."""
    base = commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(
        repo,
        "target",
        author=("Alice", "alice@example.com"),
        date="1700000000 +0000",
        committer=("Diana", "diana@example.com"),
        committer_date="1700000100 +0000",
    )
    later = commit(
        repo,
        "later",
        author=("Bob", "bob@example.com"),
        date="1700100000 +0000",
        committer=("Carol", "carol@example.com"),
        committer_date="1700100100 +0000",
    )
    expected_target = metadata(repo, target)
    expected_later = metadata(repo, later)
    expected_later_committer = committer_metadata(repo, later)

    assert ga.main([source, target, "--yes"]) == 0

    head = rev_parse(repo, "HEAD")
    assert rev_parse(repo, "HEAD^") != target
    assert rev_parse(repo, "HEAD^^") == base
    assert run_git(repo, "diff", "--quiet", later, head, check=False).returncode == 0
    assert metadata(repo, head) == expected_later
    assert committer_metadata(repo, head) == expected_later_committer

    collapsed = rev_parse(repo, "HEAD^")
    assert metadata(repo, collapsed) == expected_target
    # The collapsed commit is authored as the target but committed now.
    assert committer_metadata(repo, collapsed)[:2] == (
        "Test User",
        "test@example.com",
    )
    assert rev_parse(repo, backup_refs(repo)[0]) == later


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


def test_non_adjacent_endpoints_absorb_the_between_commits(repo: Path) -> None:
    """Commits between two non-adjacent endpoints are folded in."""
    base = commit(repo, "base")
    source = commit(repo, "source")
    commit(repo, "between")
    target = commit(repo, "target")

    assert ga.main([source, target, "--yes"]) == 0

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


def test_merge_between_endpoints_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A merge inside a non-adjacent pair is refused before anything moves."""
    base = commit(repo, "base")
    main = commit(repo, "main")
    run_git(repo, "checkout", "-q", "-b", "feature", base)
    commit(repo, "feature", filename="feature.txt")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "--no-ff", "-m", "merge feature", "feature")
    target = commit(repo, "after merge")

    assert ga.main([main, target, "--yes"]) == 1

    assert "merge" in capsys.readouterr().err.lower()
    assert rev_parse(repo, "HEAD") == target
    assert backup_refs(repo) == []


def test_range_form_collapses_onto_base_and_replays_later(repo: Path) -> None:
    """BASE..TIP keeps BASE, folds the range, and replays later commits."""
    base = commit(repo, "base")
    commit(repo, "one")
    commit(repo, "two")
    tip = commit(
        repo,
        "tip",
        author=("Alice", "alice@example.com"),
        date="1700000000 +0000",
    )
    later = commit(repo, "later")
    expected_tip = metadata(repo, tip)

    assert ga.main([f"{base}..{tip}", "--yes"]) == 0

    head = rev_parse(repo, "HEAD")
    collapsed = rev_parse(repo, "HEAD^")
    assert rev_parse(repo, "HEAD^^") == base
    assert metadata(repo, collapsed) == expected_tip
    assert run_git(repo, "diff", "--quiet", tip, collapsed, check=False).returncode == 0
    assert run_git(repo, "diff", "--quiet", later, head, check=False).returncode == 0
    assert run_git(repo, "log", "--format=%s", "--reverse").stdout.splitlines() == [
        "base",
        "tip",
        "later",
    ]


def test_source_after_target_keeps_target_metadata(repo: Path) -> None:
    """In the amend direction the target's message and author win."""
    base = commit(repo, "base")
    target = commit(
        repo,
        "target",
        author=("Alice", "alice@example.com"),
        date="1700000000 +0000",
    )
    source = commit(repo, "source")
    expected = metadata(repo, target)

    assert ga.main([source, target, "--yes"]) == 0

    head = rev_parse(repo, "HEAD")
    assert rev_parse(repo, "HEAD^") == base
    assert run_git(repo, "diff", "--quiet", source, head, check=False).returncode == 0
    assert metadata(repo, head) == expected


def test_absorbing_a_root_commit_produces_a_root_commit(repo: Path) -> None:
    """The oldest endpoint's missing parent yields a new root commit."""
    root = commit(repo, "root")
    target = commit(repo, "target")

    assert ga.main([root, target, "--yes"]) == 0

    head = rev_parse(repo, "HEAD")
    parents = run_git(repo, "rev-list", "--parents", "-n", "1", head).stdout.split()
    assert len(parents) == 1
    assert run_git(repo, "diff", "--quiet", target, head, check=False).returncode == 0


def test_existing_backup_gets_a_timestamped_name(repo: Path) -> None:
    """A backup branch name that is already taken gets a timestamp suffix."""
    base = commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    taken = f"backup/absorb-{target[:7]}"
    run_git(repo, "branch", taken, base)

    assert ga.main([source, target, "--yes"]) == 0

    refs = backup_refs(repo)
    assert len(refs) == 2
    created = next(ref for ref in refs if ref != taken)
    assert rev_parse(repo, created) == target


def test_dry_run_is_allowed_on_a_dirty_worktree(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A preview needs no clean worktree and changes nothing."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")
    (repo / "file-0.txt").write_text("changed")

    assert ga.main([source, target, "--dry-run"]) == 0

    assert "Absorb" in capsys.readouterr().out
    assert rev_parse(repo, "HEAD") == target
    assert backup_refs(repo) == []


def test_single_elided_commit_skips_confirmation(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Folding one commit needs no prompt, even without a terminal."""
    commit(repo, "base")
    source = commit(repo, "middle")
    target = commit(repo, "target")

    assert ga.main([source, target]) == 0

    assert rev_parse(repo, "HEAD") != target
    out = capsys.readouterr().out
    assert "Created" in out
    assert "Undo: git reset --soft" in out


def test_declining_confirmation_exits_zero(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Answering no is a no-op, not a failure."""
    commit(repo, "base")
    source = commit(repo, "middle")
    commit(repo, "between")
    target = commit(repo, "target")
    monkeypatch.setattr(sys, "stdin", _Terminal("n\n"))

    assert ga.main([source, target]) == 0
    assert rev_parse(repo, "HEAD") == target
    assert backup_refs(repo) == []


def test_confirmation_required_without_a_terminal(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --yes and without a terminal a multi-commit rewrite is refused."""
    commit(repo, "base")
    source = commit(repo, "middle")
    commit(repo, "between")
    target = commit(repo, "target")

    assert ga.main([source, target]) == 1

    assert "terminal" in capsys.readouterr().err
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


@pytest.mark.parametrize("date", ["1700000000 +0000", "0 -0530", "-1 +0000"])
def test_parse_identity_accepts_raw_dates(date: str) -> None:
    """Timestamp with timezone, including negative epochs, is parsed."""
    name, email, parsed = ga.parse_identity(
        f"Alice <alice@example.com> {date}", "author"
    )
    assert (name, email, parsed) == ("Alice", "alice@example.com", date)


@pytest.mark.parametrize(
    "date", ["1700000000", "1700000000 +00", "soon +0000", "1700000000 +00000"]
)
def test_parse_identity_rejects_malformed_dates(date: str) -> None:
    """Anything that is not a raw timestamp is refused."""
    with pytest.raises(ga.AbsorbError, match="cannot parse author date"):
        ga.parse_identity(f"Alice <alice@example.com> {date}", "author")
