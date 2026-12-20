#!/usr/bin/env pytest
"""Tests for git-review."""

from __future__ import annotations

import io
import json
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import GitRepo


@pytest.fixture
def gr(load_script):
    """Load the git-review script as a module."""
    return load_script("git-review", "git_review")


def make_remote(repo: GitRepo, tmp_path: Path) -> Path:
    """Create a bare origin remote and return its path."""
    remote = tmp_path / "remote.git"
    repo.run_git("init", "-q", "--bare", str(remote))
    repo.run_git("remote", "add", "origin", str(remote))
    return remote


def repo_git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in *path* and return the completed process."""
    return subprocess.run(
        ["git", *args],
        cwd=path,
        text=True,
        capture_output=True,
        check=True,
    )


def remote_head(remote: Path, branch: str = "main") -> str:
    """Return the commit at *branch* in the bare *remote*."""
    result = repo_git(remote, "rev-parse", f"refs/heads/{branch}")
    return result.stdout.strip()


def remote_subjects(remote: Path, base: str, branch: str = "main") -> list[str]:
    """Return the subjects added to the remote branch after *base*."""
    result = repo_git(remote, "log", "--reverse", "--format=%s", f"{base}..refs/heads/{branch}")
    return result.stdout.splitlines()


def review(gr, monkeypatch: pytest.MonkeyPatch, keys: str, *args: str) -> int:
    """Run git-review's main with *keys* as the scripted stdin."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(keys))
    return gr.main(list(args))


def pushed_base(repo: GitRepo, tmp_path: Path) -> tuple[Path, str]:
    """Commit one file, push it, and return the remote and its tip."""
    base = repo.commit_file("base.txt", "base\n", "base commit")
    remote = make_remote(repo, tmp_path)
    repo.run_git("push", "-q", "-u", "origin", "main")
    return remote, base


def lines_text(count: int = 20) -> str:
    """Return numbered lines for line-overlap tests."""
    return "".join(f"line{number:02d}\n" for number in range(1, count + 1))


def replace_line(path: Path, number: int, text: str) -> None:
    """Replace 1-based line *number* in *path* with *text*."""
    lines = path.read_text().splitlines(keepends=True)
    lines[number - 1] = text + "\n"
    path.write_text("".join(lines))


def lines_base(git_repo: GitRepo, tmp_path: Path) -> None:
    """Push a base commit that already contains the numbered lines."""
    git_repo.commit_file("lines.txt", lines_text(), "base lines")
    make_remote(git_repo, tmp_path)
    git_repo.run_git("push", "-q", "-u", "origin", "main")


def lines_repo(git_repo: GitRepo, tmp_path: Path, target_line: int, later_line: int) -> None:
    """Commit a target line change followed by a later line change."""
    lines_base(git_repo, tmp_path)
    replace_line(git_repo.file("lines.txt"), target_line, f"line{target_line:02d} target")
    git_repo.run_git("add", "--", "lines.txt")
    git_repo.run_git("commit", "-m", "target")
    replace_line(git_repo.file("lines.txt"), later_line, f"line{later_line:02d} changed")
    git_repo.run_git("add", "--", "lines.txt")
    git_repo.run_git("commit", "-m", "later")


def assistant_editing_line(number: int, calls: list[str]) -> Callable[[str, str, str], int]:
    """Make the fake assistant replace a numbered line in lines.txt."""

    def fake_assistant(root: str, name: str, prompt: str) -> int:
        calls.append(name)
        replace_line(Path(root, "lines.txt"), number, f"line{number:02d} edited")
        return 0

    return fake_assistant


def pending_ref(repo: GitRepo) -> str:
    """Return any pending assistant refs, for asserting cleanup."""
    return repo.output("for-each-ref", "--format=%(refname)", "refs/git-review/")


def test_unpushed_commits_are_oldest_first(gr, git_repo: GitRepo) -> None:
    """The review order follows the order the commits will be pushed."""
    base = git_repo.commit_file("base.txt", "base\n", "base")
    first = git_repo.commit_file("first.txt", "first\n", "first")
    second = git_repo.commit_file("second.txt", "second\n", "second")

    assert gr.unpushed_commits(git_repo.path, base) == [first, second]


def test_push_argv_leases_the_observed_remote_tip(gr) -> None:
    """A push refuses to overwrite a branch that moved after review started."""
    old = "1" * 40
    sha = "2" * 40

    assert gr.push_argv("origin", "main", sha, old) == [
        "git",
        "push",
        f"--force-with-lease=refs/heads/main:{old}",
        "origin",
        f"{sha}:refs/heads/main",
    ]


def test_push_argv_creates_a_missing_remote_branch(gr) -> None:
    """Without a remote tip there is no lease to check."""
    sha = "2" * 40

    assert gr.push_argv("origin", "main", sha, None) == [
        "git",
        "push",
        "origin",
        f"{sha}:refs/heads/main",
    ]


def test_split_upstream_keeps_slashes_in_the_branch(gr) -> None:
    """Only the first slash separates the remote from the branch."""
    assert gr.split_upstream("origin/feature/x") == ("origin", "feature/x")


def test_staged_changes_become_a_commit_to_review(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing unpushed and staged work: commit it, then review the commit."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.file("base.txt").write_text("changed\n")
    git_repo.run_git("add", "--", "base.txt")

    def message(root: str) -> str:
        assert root == str(git_repo.path)
        return "wip: staged change"

    monkeypatch.setattr(gr, "wip_message", message)

    assert review(gr, monkeypatch, "y\n") == 0

    assert remote_subjects(remote, base) == ["wip: staged change"]


def test_tracked_changes_are_staged_but_untracked_files_stay(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unstaged tracked work is committed with git add -u; untracked stays."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.file("base.txt").write_text("changed\n")
    git_repo.file("notes.txt").write_text("scratch\n")
    monkeypatch.setattr(gr, "wip_message", lambda _root: "wip: tracked change")

    assert review(gr, monkeypatch, "y\n") == 0

    assert remote_subjects(remote, base) == ["wip: tracked change"]
    assert git_repo.output("status", "--porcelain", "--", "notes.txt") == ("?? notes.txt")


def test_only_staged_changes_are_committed(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partly staged worktree commits the index and leaves the rest alone."""
    git_repo.commit_file("base.txt", "base\n", "base")
    git_repo.commit_file("other.txt", "old\n", "other")
    make_remote(git_repo, tmp_path)
    git_repo.run_git("push", "-q", "-u", "origin", "main")
    git_repo.file("base.txt").write_text("staged\n")
    git_repo.run_git("add", "--", "base.txt")
    git_repo.file("other.txt").write_text("unstaged\n")
    monkeypatch.setattr(gr, "wip_message", lambda _root: "wip: staged only")

    assert review(gr, monkeypatch, "y\n") == 0

    assert git_repo.output("show", "--name-only", "--format=", "HEAD") == "base.txt"
    assert git_repo.file("other.txt").read_text() == "unstaged\n"
    status = git_repo.run_git("status", "--porcelain", "--", "base.txt", "other.txt")
    assert status.stdout == " M other.txt\n"


def test_dry_run_does_not_commit_staged_changes(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A dry run describes the commit without creating it."""
    _remote, base = pushed_base(git_repo, tmp_path)
    git_repo.file("base.txt").write_text("changed\n")
    git_repo.run_git("add", "--", "base.txt")

    assert review(gr, monkeypatch, "", "--dry-run") == 0

    assert git_repo.rev_parse() == base
    assert "would commit staged changes" in capsys.readouterr().out


def test_untracked_files_alone_leave_nothing_to_push(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Untracked files never produce a review commit."""
    _remote, base = pushed_base(git_repo, tmp_path)
    git_repo.file("notes.txt").write_text("scratch\n")

    assert review(gr, monkeypatch, "") == 0

    assert git_repo.rev_parse() == base
    assert "Nothing to push" in capsys.readouterr().out


def test_approving_then_pushing_queues_only_that_commit(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """y approves, p pushes the oldest approved run, and later work stays local."""
    remote, _ = pushed_base(git_repo, tmp_path)
    first = git_repo.commit_file("first.txt", "first\n", "first")
    second = git_repo.commit_file("second.txt", "second\n", "second")

    assert review(gr, monkeypatch, "y\np\nq\n") == 0

    assert remote_head(remote) == first
    assert git_repo.rev_parse() == second


def test_approving_the_last_commit_pushes_the_queue(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Approving the last commit pushes every approved commit and ends the review."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("first.txt", "first\n", "first")
    last = git_repo.commit_file("second.txt", "second\n", "second")

    assert review(gr, monkeypatch, "y\ny\n") == 0

    assert remote_head(remote) == last
    assert remote_subjects(remote, base) == ["first", "second"]
    out = capsys.readouterr().out
    assert "pushed 2 commit(s)" in out
    assert "commit(s) left local" not in out


def test_no_push_prints_the_command_and_leaves_the_remote_alone(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """--no-push ends the review with the command instead of running it."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--no-push") == 0

    assert remote_head(remote) == base
    out = capsys.readouterr().out
    assert "\ngit push\n" in out
    assert "--force-with-lease" not in out


def test_auto_push_refuses_a_diverged_remote(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An automatic push must not replace commits the remote added."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.run_git("commit", "--amend", "-q", "-m", "rewritten base")
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--base", "HEAD~1") == 0

    assert remote_head(remote) == base
    assert "does not contain" in capsys.readouterr().out


def test_a_rewritten_remote_tip_keeps_the_leased_push_command(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A bare push cannot replace remote commits, so the lease stays explicit."""
    _remote, base = pushed_base(git_repo, tmp_path)
    git_repo.run_git("commit", "--amend", "-q", "-m", "rewritten base")
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--base", "HEAD~1", "--no-push") == 0

    out = capsys.readouterr().out
    assert f"--force-with-lease=refs/heads/main:{base}" in out


def test_matching_push_default_keeps_the_explicit_command(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A bare push under push.default=matching sends branches the review never saw."""
    _remote, _base = pushed_base(git_repo, tmp_path)
    git_repo.run_git("config", "push.default", "matching")
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--no-push") == 0

    out = capsys.readouterr().out
    assert "--force-with-lease" in out


def test_a_different_current_branch_keeps_the_explicit_command(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A bare push sends the checked-out branch, which is not the reviewed one."""
    _remote, base = pushed_base(git_repo, tmp_path)
    git_repo.run_git("checkout", "-q", "-b", "side")
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--branch", "main", "--no-push") == 0

    out = capsys.readouterr().out
    assert f"--force-with-lease=refs/heads/main:{base}" in out


def test_p_does_not_push_past_an_unapproved_commit(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An approved later commit waits until the older commits are approved."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("first.txt", "first\n", "first")
    git_repo.commit_file("second.txt", "second\n", "second")
    git_repo.commit_file("third.txt", "third\n", "third")

    assert review(gr, monkeypatch, "]\ny\np\nq\n") == 0

    assert remote_head(remote) == base


def test_p_pushes_every_approved_commit_from_the_oldest(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """p sends the whole oldest approved run in one push."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    second = git_repo.commit_file("b.txt", "b\n", "B")
    third = git_repo.commit_file("c.txt", "c\n", "C")

    assert review(gr, monkeypatch, "y\ny\np\nq\n") == 0

    assert remote_head(remote) == second
    assert remote_subjects(remote, base) == ["A", "B"]
    assert git_repo.rev_parse() == third


def test_u_unapproves_the_displayed_commit(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mistaken approval can be dropped before p runs."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("first.txt", "first\n", "first")
    git_repo.commit_file("second.txt", "second\n", "second")

    assert review(gr, monkeypatch, "y\n[\nu\np\nq\n") == 0

    assert remote_head(remote) == base


def test_i_reorders_approved_first_and_keeps_approvals(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """i moves approved commits to the front and p pushes them past the rest."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")
    git_repo.commit_file("c.txt", "c\n", "C")
    git_repo.commit_file("d.txt", "d\n", "D")
    git_repo.run_git("config", "sequence.editor", "true")
    git_repo.run_git("config", "core.editor", "true")

    # Approve A, skip B, approve C, reorder approved first, then push A and C.
    assert review(gr, monkeypatch, "y\n]\ny\ni\np\nq\n") == 0

    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["A", "C", "B", "D"]
    assert remote_subjects(remote, base) == ["A", "C"]


@pytest.mark.parametrize("mask", range(1 << 4))
def test_approved_first_never_shortens_the_prefix(gr, mask: int) -> None:
    """Moving approved units forward never loses an approved prefix entry."""
    subjects = ["A", "B", "C", "D"]
    units = [gr.RebaseUnit([f"pick {i} # {subject}\n"], [str(i)], subject) for i, subject in enumerate(subjects)]
    approved = {str(i) for i in range(len(subjects)) if mask & (1 << i)}

    def prefix(ordered):
        count = 0
        for unit in ordered:
            if not unit.approved(approved):
                break
            count += 1
        return count

    assert prefix(gr.order_units(units, approved)) >= prefix(units)


def test_i_auto_aborts_when_the_reorder_conflicts(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A conflicting approved-first rebase restores the original history."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("conflict.txt", "A\n", "A")
    git_repo.commit_file("conflict.txt", "B\n", "B")
    git_repo.commit_file("later.txt", "C\n", "C")
    git_repo.run_git("config", "sequence.editor", "true")
    git_repo.run_git("config", "core.editor", "true")

    # Approve only B; putting it first conflicts with A's patch.
    assert review(gr, monkeypatch, "]\ny\ni\nq\n") == 0

    assert not git_repo.has_rebase_state()
    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["A", "B", "C"]
    assert remote_head(remote) == base


def test_quitting_leaves_all_commits_local(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quitting before approving anything pushes nothing."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("first.txt", "first\n", "first")

    assert review(gr, monkeypatch, "q\n") == 0

    assert remote_head(remote) == base


def test_dry_run_prints_the_push_without_pushing(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """--dry-run reports the command but leaves the remote alone."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("first.txt", "first\n", "first")
    git_repo.commit_file("second.txt", "second\n", "second")

    assert review(gr, monkeypatch, "y\np\nq\n", "--dry-run") == 0

    assert remote_head(remote) == base
    assert "git push" in capsys.readouterr().out


def test_i_autosquashes_fixups(gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """i still folds fixup commits and returns to the review."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "one\n", "change the file")
    git_repo.commit_file("file.txt", "two\n", "fixup! change the file")
    git_repo.run_git("config", "sequence.editor", "true")
    git_repo.run_git("config", "core.editor", "true")

    assert review(gr, monkeypatch, "i\nq\n") == 0

    assert git_repo.output("rev-list", "--count", f"{base}..HEAD") == "1"
    assert git_repo.file("file.txt").read_text() == "two\n"
    assert git_repo.output("log", "-1", "--format=%s") == "change the file"


def test_e_edits_the_whole_commit(gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """e edits the displayed commit with git edit."""
    pushed_base(git_repo, tmp_path)
    sha = git_repo.commit_file("file.txt", "one\n", "change the file")
    calls: list[str] = []

    def fake_edit(root, commit):
        calls.append(commit)
        return 0

    monkeypatch.setattr(gr, "edit_commit", fake_edit)

    assert review(gr, monkeypatch, "e\nq\n") == 0

    assert calls == [sha]


@pytest.mark.parametrize("staged", [False, True], ids=["unstaged", "staged"])
def test_e_explains_dirty_changes_instead_of_running_git_edit(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    staged: bool,
) -> None:
    """e names the clean-tree requirement instead of git edit's own error."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "one\n", "change the file")
    git_repo.file("base.txt").write_text("dirty\n")
    if staged:
        git_repo.run_git("add", "--", "base.txt")
    calls: list[str] = []

    def fake_edit(root, commit):
        calls.append(commit)
        return 0

    monkeypatch.setattr(gr, "edit_commit", fake_edit)

    assert review(gr, monkeypatch, "e\nq\n") == 0

    assert calls == []
    assert "git edit needs a clean worktree and index" in capsys.readouterr().out


def test_e_runs_git_edit_with_only_untracked_files(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Untracked files do not stop git edit, so e still runs."""
    pushed_base(git_repo, tmp_path)
    sha = git_repo.commit_file("file.txt", "one\n", "change the file")
    git_repo.file("notes.txt").write_text("scratch\n")
    calls: list[str] = []

    def fake_edit(root, commit):
        calls.append(commit)
        return 0

    monkeypatch.setattr(gr, "edit_commit", fake_edit)

    assert review(gr, monkeypatch, "e\nq\n") == 0

    assert calls == [sha]


@pytest.mark.parametrize(
    ("key", "assistant"),
    [
        ("o", "opencode"),
        ("c", "copilot"),
    ],
)
def test_ai_assistant_receives_the_commit_context(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    assistant: str,
) -> None:
    """AI actions identify the displayed commit and its whole diff."""
    pushed_base(git_repo, tmp_path)
    sha = git_repo.commit_file("file.txt", "one\n", "change the file")
    calls: list[tuple[str, str]] = []

    def fake_assistant(root, name, prompt):
        calls.append((name, prompt))
        return 0

    monkeypatch.setattr(gr, "run_assistant", fake_assistant)

    assert review(gr, monkeypatch, f"{key}\nq\n") == 0

    assert len(calls) == 1
    name, prompt = calls[0]
    assert name == assistant
    assert sha in prompt
    assert "change the file" in prompt
    assert "whole commit" in prompt
    assert "Wait for the user" in prompt
    assert "Do not inspect" in prompt
    assert "Leave" in prompt
    assert "unstaged and uncommitted" in prompt


def test_ai_assistant_returns_to_a_refreshed_review(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The review redraws the rewritten commit after the assistant exits."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "one\n", "before")

    def fake_assistant(root, name, prompt):
        Path(root, "file.txt").write_text("after\n")
        subprocess.run(
            ["git", "add", "file.txt"],
            cwd=root,
            check=True,
        )
        subprocess.run(
            ["git", "commit", "--amend", "--no-edit"],
            cwd=root,
            check=True,
        )
        return 0

    monkeypatch.setattr(gr, "run_assistant", fake_assistant)

    assert review(gr, monkeypatch, "o\nq\n") == 0

    assert "after" in capsys.readouterr().out


def test_ai_assistant_amends_the_target_programmatically(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Assistant edits are amended without asking the assistant to commit."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "before\n", "target")

    def fake_assistant(root, name, prompt):
        Path(root, "file.txt").write_text("after\n")
        return 0

    monkeypatch.setattr(gr, "run_assistant", fake_assistant)

    assert review(gr, monkeypatch, "o\nq\n") == 0

    assert git_repo.output("rev-list", "--count", f"{base}..HEAD") == "1"
    assert git_repo.output("log", "-1", "--format=%s") == "target"
    assert git_repo.file("file.txt").read_text() == "after\n"


def test_ai_assistant_rebases_an_older_target_programmatically(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Assistant edits to an older commit are rebased onto later commits."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "before\n", "target")
    git_repo.commit_file("later.txt", "later\n", "later")

    def fake_assistant(root, name, prompt):
        Path(root, "file.txt").write_text("after\n")
        return 0

    monkeypatch.setattr(gr, "run_assistant", fake_assistant)

    assert review(gr, monkeypatch, "o\nq\n") == 0

    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["target", "later"]
    assert git_repo.file("file.txt").read_text() == "after\n"
    assert git_repo.file("later.txt").read_text() == "later\n"


def test_ai_assistant_preserves_unrelated_worktree_changes(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uncommitted changes outside the assistant edit survive the rewrite."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("file.txt", "before\n", "target")
    git_repo.file("unrelated.txt").write_text("keep\n")

    def fake_assistant(root, name, prompt):
        Path(root, "file.txt").write_text("after\n")
        return 0

    monkeypatch.setattr(gr, "run_assistant", fake_assistant)

    assert review(gr, monkeypatch, "o\nq\n") == 0

    assert git_repo.file("file.txt").read_text() == "after\n"
    assert git_repo.file("unrelated.txt").read_text() == "keep\n"
    assert "?? unrelated.txt" in git_repo.output("status", "--short")


def test_A_amends_the_displayed_commit_into_its_parent(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folds the displayed commit into its parent, keeping the parent's message."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "]\nA\nq\n") == 0

    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["A"]
    assert git_repo.file("a.txt").read_text() == "a\n"
    assert git_repo.file("b.txt").read_text() == "b\n"
    git_repo.assert_no_transient_state()


def test_A_replays_the_later_commits_onto_the_amended_parent(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Amending an older commit leaves the commits after it on top."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    second = git_repo.commit_file("b.txt", "b\n", "B")
    git_repo.commit_file("c.txt", "c\n", "C")

    assert review(gr, monkeypatch, "]\nA\nq\n") == 0

    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["A", "C"]
    # The amended parent has the tree of the commit that was folded into it.
    assert git_repo.output("diff", "--stat", second, "HEAD^") == ""
    assert git_repo.file("c.txt").read_text() == "c\n"


def test_A_refuses_the_oldest_commit(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The oldest unpushed commit has no parent in the review to amend into."""
    _, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "A\nq\n") == 0

    assert git_repo.output("log", "--reverse", "--format=%s", f"{base}..HEAD").splitlines() == ["A", "B"]
    assert "no parent" in capsys.readouterr().out.lower()


def test_A_keeps_an_approved_parent_in_the_push_queue(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Folding the next commit into an approved parent pushes the amended parent."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "y\nA\np\nq\n") == 0

    assert remote_subjects(remote, base) == ["A"]
    assert remote_head(remote) == git_repo.rev_parse()


def test_A_approves_the_amended_commit_and_shows_the_next_commit(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The folded commit is already approved, so the review moves past it."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")
    git_repo.commit_file("c.txt", "c\n", "C")

    assert review(gr, monkeypatch, "]\nA\nq\n") == 0

    amended = git_repo.rev_parse("HEAD^")
    assert gr.load_approvals(git_repo.path) == {amended}
    after_amend = capsys.readouterr().out.split("amended ", 1)[1]
    assert "commit 2/2" in after_amend
    assert "  C" in after_amend


def test_A_on_the_last_commit_pushes_the_amended_queue(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Amending the last commit ends the review the way approving it does."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "]\nA\n") == 0

    assert remote_subjects(remote, base) == ["A"]
    assert remote_head(remote) == git_repo.rev_parse()
    assert not gr.approvals_path(git_repo.path).exists()


def test_A_preserves_unrelated_worktree_changes(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uncommitted changes outside the amend survive the history rewrite."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")
    git_repo.file("unrelated.txt").write_text("keep\n")

    assert review(gr, monkeypatch, "]\nA\nq\n") == 0

    assert git_repo.file("unrelated.txt").read_text() == "keep\n"
    assert "?? unrelated.txt" in git_repo.output("status", "--short")
    git_repo.assert_no_transient_state()


def test_ai_assistant_warns_before_starting_when_later_commits_touch_this_commit(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A risky target commit asks before launching the assistant."""
    lines_repo(git_repo, tmp_path, target_line=2, later_line=6)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(2, calls))

    assert review(gr, monkeypatch, "o\nq\n") == 0

    out = capsys.readouterr().out
    assert "touch this commit's lines" in out
    assert "press o again to start the assistant" in out
    assert "assistant start cancelled" in out
    assert calls == []
    content = git_repo.file("lines.txt").read_text()
    assert "line02 target" in content
    assert "line06 changed" in content
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


@pytest.mark.parametrize("key", ["o", "c"])
def test_ai_assistant_checks_both_times_and_applies_on_yes(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str,
) -> None:
    """The second key starts the assistant; y then applies its risky edit."""
    lines_repo(git_repo, tmp_path, target_line=2, later_line=6)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(2, calls))

    assert review(gr, monkeypatch, f"{key}\n{key}\ny\nq\n") == 0

    out = capsys.readouterr().out
    assert f"press {key} again to start the assistant" in out
    assert "apply the assistant edit anyway? [y/N]" in out
    content = git_repo.file("lines.txt").read_text()
    assert "line02 edited" in content
    assert "line06 changed" in content
    assert len(calls) == 1
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


def test_ai_assistant_discards_the_edit_on_no(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A risky assistant edit is discarded when the user answers no."""
    lines_repo(git_repo, tmp_path, target_line=15, later_line=6)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(2, calls))

    assert review(gr, monkeypatch, "o\nn\nq\n") == 0

    out = capsys.readouterr().out
    assert "apply the assistant edit anyway? [y/N]" in out
    assert "assistant edit discarded" in out
    content = git_repo.file("lines.txt").read_text()
    assert "line15 target" in content
    assert "line06 changed" in content
    assert "line02 edited" not in content
    assert len(calls) == 1
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


def test_ai_assistant_applies_the_edit_on_yes(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A risky assistant edit is applied when the user answers yes."""
    lines_repo(git_repo, tmp_path, target_line=15, later_line=6)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(2, calls))

    assert review(gr, monkeypatch, "o\ny\nq\n") == 0

    content = git_repo.file("lines.txt").read_text()
    assert "line15 target" in content
    assert "line02 edited" in content
    assert "line06 changed" in content
    assert len(calls) == 1
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


def test_ai_assistant_confirmed_conflict_restores_the_history(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Confirming a doomed rewrite still restores the original history."""
    lines_repo(git_repo, tmp_path, target_line=2, later_line=2)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(2, calls))

    assert review(gr, monkeypatch, "o\no\ny\nq\n") == 0

    out = capsys.readouterr().out
    assert "history rewrite conflicted" in out
    content = git_repo.file("lines.txt").read_text()
    assert "line02 edited" not in content
    assert "line02 changed" in content
    assert len(calls) == 1
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


def test_ai_assistant_applies_without_asking_when_lines_are_far_apart(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Distant edits need no confirmation before or after the assistant."""
    lines_repo(git_repo, tmp_path, target_line=15, later_line=6)
    calls: list[str] = []
    monkeypatch.setattr(gr, "run_assistant", assistant_editing_line(15, calls))

    assert review(gr, monkeypatch, "o\nq\n") == 0

    out = capsys.readouterr().out
    assert "touch this commit's lines" not in out
    assert "apply the assistant edit anyway" not in out
    content = git_repo.file("lines.txt").read_text()
    assert "line15 edited" in content
    assert "line06 changed" in content
    assert len(calls) == 1
    assert pending_ref(git_repo) == ""
    git_repo.assert_no_transient_state()


def test_review_requires_an_upstream_or_explicit_base(
    gr, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Without somewhere to compare against, the range is ambiguous."""
    git_repo.commit_file("file.txt", "one\n", "commit")

    assert review(gr, monkeypatch, "") != 0
    err = capsys.readouterr().err
    assert "upstream" in err
    assert "git audit" in err


def test_approvals_live_in_the_git_directory(gr, git_repo: GitRepo) -> None:
    """Review state stays inside .git so it does not show up as a worktree file."""
    path = gr.approvals_path(git_repo.path)

    assert path.is_relative_to(git_repo.git_dir())
    assert path.name == "state.sqlite"


def test_legacy_json_approvals_are_migrated(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An old approvals.json file is imported into SQLite and removed."""
    remote, _base = pushed_base(git_repo, tmp_path)
    tip = git_repo.commit_file("a.txt", "a\n", "A")
    legacy = git_repo.git_dir() / "git-review" / "approvals.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps({"version": 1, "approved": [tip]}))

    assert review(gr, monkeypatch, "") == 0

    assert remote_head(remote) == tip
    assert not legacy.exists()


def test_approvals_are_stored_in_sqlite(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saved approvals use a SQLite state file, not JSON."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\nq\n", "--no-push") == 0

    path = gr.approvals_path(git_repo.path)
    assert path.read_bytes().startswith(b"SQLite format 3\0")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT sha FROM approved").fetchall() == [
            (git_repo.rev_parse(),)
        ]


def test_q_keeps_approvals_and_the_next_review_resumes_past_them(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An approval made before quitting is not asked for again."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")
    git_repo.commit_file("c.txt", "c\n", "C")

    # Approve A, then quit before looking at B and C.
    assert review(gr, monkeypatch, "y\nq\n") == 0
    # The next run starts at B; approving it and pushing sends A and B.
    assert review(gr, monkeypatch, "y\np\nq\n") == 0

    assert remote_subjects(remote, base) == ["A", "B"]
    assert git_repo.output("log", "-1", "--format=%s") == "C"


def test_resuming_reports_the_saved_approvals(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The restored queue is announced so the resumed position is unsurprising."""
    pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "y\nq\n") == 0
    capsys.readouterr()

    assert review(gr, monkeypatch, "q\n") == 0
    assert "resumed with 1 approved commit(s)" in capsys.readouterr().out


def test_an_entirely_approved_queue_is_pushed_when_resumed(
    gr,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the saved queue covers every commit, the next run pushes it."""
    remote, base = pushed_base(git_repo, tmp_path)
    tip = git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\n", "--no-push") == 0
    assert remote_head(remote) == base
    capsys.readouterr()

    assert review(gr, monkeypatch, "") == 0
    out = capsys.readouterr().out
    assert "pushed 1 commit(s)" in out
    assert remote_head(remote) == tip


def test_pushing_forgets_the_saved_approvals(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pushed commits are dropped from the saved queue instead of piling up."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")

    assert review(gr, monkeypatch, "y\np\nq\n") == 0

    assert remote_subjects(remote, base) == ["A"]
    assert not gr.approvals_path(git_repo.path).exists()


def test_dry_run_keeps_no_approvals(gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dry run must not leave a queue that changes a later real run."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")

    assert review(gr, monkeypatch, "y\np\nq\n", "--dry-run") == 0
    assert not gr.approvals_path(git_repo.path).exists()

    assert review(gr, monkeypatch, "p\nq\n") == 0
    assert remote_head(remote) == base


def test_approvals_for_commits_outside_the_review_do_not_count(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale approval must not approve a different unpushed commit."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    gr.save_approvals(git_repo.path, {"f" * 40})

    assert review(gr, monkeypatch, "p\nq\n") == 0

    assert remote_head(remote) == base


def test_ctrl_c_keeps_the_approvals_made_so_far(
    gr, git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An interrupt after approving must still leave a resumable queue."""
    remote, base = pushed_base(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "a\n", "A")
    git_repo.commit_file("b.txt", "b\n", "B")
    original = gr.read_key
    keys = iter(["y"])

    def interrupt_after_the_first_key(prompt):
        key = next(keys, None)
        if key is None:
            raise KeyboardInterrupt
        return key

    monkeypatch.setattr(gr, "read_key", interrupt_after_the_first_key)
    with pytest.raises(KeyboardInterrupt):
        gr.main([])
    monkeypatch.setattr(gr, "read_key", original)

    assert review(gr, monkeypatch, "p\nq\n") == 0
    assert remote_subjects(remote, base) == ["A"]
