#!/usr/bin/env pytest
"""Tests for git-publish."""

from __future__ import annotations

import io
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import GitRepo


@pytest.fixture(autouse=True)
def allow_bare_repository_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let test helpers run git -C on bare repos despite safe.bareRepository=explicit."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.bareRepository")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "all")


@pytest.fixture
def gp(load_script):
    """Load the git-publish script as a module."""
    return load_script("git-publish", "git_publish")


def review(gp, monkeypatch: pytest.MonkeyPatch, keys: str, *args: str) -> int:
    """Run git-publish's main with *keys* as scripted stdin."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(keys))
    return gp.main(list(args))


def make_remote(repo: GitRepo, tmp_path: Path, name: str = "public.git") -> Path:
    """Create a bare public remote and return its path."""
    remote = tmp_path.parent / f"{tmp_path.name}-{name}"
    repo.run_git("init", "-q", "--bare", str(remote))
    return remote


def bare_git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in a bare repository and return the completed process."""
    return subprocess.run(
        ["git", "-C", str(path), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def bare_output(path: Path, *args: str) -> str:
    """Run git in a bare repository and return stripped stdout."""
    result = bare_git(path, *args)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def state_rows(gp, repo: GitRepo, query: str) -> list[tuple]:
    """Run a query against the repository's publish state database."""
    with sqlite3.connect(gp.state_path(repo.path)) as conn:
        return conn.execute(query).fetchall()


def test_init_creates_sqlite_state_and_public_bare_repo(gp, git_repo: GitRepo, tmp_path: Path, capsys) -> None:
    """init creates .git/git-publish/state.sqlite and a bare public repo."""
    remote = make_remote(git_repo, tmp_path)

    assert gp.main(["init", str(remote), "--branch", "trunk"]) == 0

    state = gp.state_path(git_repo.path)
    public = gp.public_repo_path(git_repo.path)
    assert state.name == "state.sqlite"
    assert state.is_relative_to(git_repo.git_dir() / "git-publish")
    assert state.read_bytes().startswith(b"SQLite format 3\0")
    assert public.is_relative_to(git_repo.git_dir() / "git-publish")
    assert bare_output(public, "rev-parse", "--is-bare-repository") == "true"
    assert bare_output(public, "symbolic-ref", "HEAD") == "refs/heads/trunk"
    assert state_rows(
        gp,
        git_repo,
        "SELECT name, url, branch, is_default FROM remotes",
    ) == [("origin", str(remote), "trunk", 1)]
    assert gp.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "origin" in out
    assert str(remote) in out


def test_remote_subcommands_manage_public_remotes(gp, git_repo: GitRepo, tmp_path: Path, capsys) -> None:
    """Public remotes can be added, listed, changed, defaulted, and removed."""
    first = make_remote(git_repo, tmp_path, "one.git")
    second = make_remote(git_repo, tmp_path, "two.git")

    assert gp.main(["remote", "add", "one", str(first), "--branch", "main"]) == 0
    assert gp.main(["remote", "add", "two", str(second), "--branch", "dev"]) == 0
    assert gp.main(["remote", "list"]) == 0
    listed = capsys.readouterr().out
    assert "one" in listed and str(first) in listed
    assert "two" in listed and str(second) in listed
    assert "default" in listed

    assert gp.main(["remote", "default", "two"]) == 0
    assert state_rows(gp, git_repo, "SELECT name FROM remotes WHERE is_default = 1") == [("two",)]

    assert gp.main(["remote", "set-url", "two", str(first)]) == 0
    assert gp.main(["remote", "set-branch", "two", "release"]) == 0
    assert state_rows(gp, git_repo, "SELECT url, branch FROM remotes WHERE name = 'two'") == [(str(first), "release")]

    assert gp.main(["remote", "remove", "one"]) == 0
    assert state_rows(gp, git_repo, "SELECT name FROM remotes") == [("two",)]
    assert gp.main(["remote", "remove", "two"]) == 0
    assert state_rows(gp, git_repo, "SELECT name FROM remotes") == []
    assert gp.main(["remote", "list"]) == 0
    assert "no public remotes" in capsys.readouterr().out.lower()


def test_review_approves_head_snapshots_and_skips_ignored_files(
    gp,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    """Approving records the HEAD blob and mode, with full-file review."""
    git_repo.commit_file("src/app.py", "print('hello')\n", "private message")
    git_repo.commit_file("docs/guide.md", "# guide\n", "docs")
    git_repo.commit_file("assets/logo.svg", "<svg/>\n", "svg")
    git_repo.file("src/link.py").symlink_to("app.py")
    git_repo.run_git("add", "--", "src/link.py")
    git_repo.run_git("commit", "-m", "link")

    assert review(gp, monkeypatch, "y\ny\nq\n") == 0

    out = capsys.readouterr().out
    assert "print('hello')" in out
    assert "# guide" in out
    assert "new file mode" in out
    assert "logo.svg" not in out
    assert "link.py" not in out
    assert state_rows(
        gp,
        git_repo,
        "SELECT path, blob_sha, mode FROM approved ORDER BY path",
    ) == [
        ("docs/guide.md", git_repo.output("rev-parse", "HEAD:docs/guide.md"), "100644"),
        ("src/app.py", git_repo.output("rev-parse", "HEAD:src/app.py"), "100644"),
    ]
    assert state_rows(gp, git_repo, "SELECT action, path FROM events ORDER BY id") == [
        ("approve", "docs/guide.md"),
        ("approve", "src/app.py"),
    ]


def test_review_resumes_at_the_first_unapproved_file(
    gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Already-approved files are skipped when the review resumes."""
    git_repo.commit_file("a.py", "ALPHA\n", "a")
    git_repo.commit_file("b.py", "BETA\n", "b")

    assert review(gp, monkeypatch, "y\nq\n") == 0
    capsys.readouterr()
    assert review(gp, monkeypatch, "q\n") == 0

    out = capsys.readouterr().out
    assert "BETA" in out
    assert "ALPHA" not in out


def test_review_resumes_at_new_files_before_stale_approvals(
    gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A never-approved file is shown before an approved file that changed."""
    git_repo.commit_file("a.py", "ALPHA\n", "a")
    assert review(gp, monkeypatch, "y\nq\n") == 0
    git_repo.commit_file("a.py", "ALPHA TWO\n", "update a")
    git_repo.commit_file("b.py", "BETA\n", "b")
    capsys.readouterr()

    assert review(gp, monkeypatch, "q\n") == 0

    out = capsys.readouterr().out
    assert "BETA" in out
    assert "ALPHA TWO" not in out


def test_approve_advances_to_new_files_before_stale_approvals(
    gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Approving a new file moves on to the next new file, not a stale one."""
    git_repo.commit_file("a.py", "ALPHA\n", "a")
    assert review(gp, monkeypatch, "y\nq\n") == 0
    git_repo.commit_file("a.py", "ALPHA TWO\n", "update a")
    git_repo.commit_file("b.py", "BETA\n", "b")
    git_repo.commit_file("c.py", "GAMMA\n", "c")
    capsys.readouterr()

    assert review(gp, monkeypatch, "y\nq\n") == 0

    out = capsys.readouterr().out
    assert "GAMMA" in out
    assert "ALPHA TWO" not in out


def test_mixed_unapproved_and_stale_files_resume_and_advance_in_order(
    gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Resume and approve visit all never-approved files before any stale approval."""
    git_repo.commit_file("a.py", "ALPHA\n", "a")
    git_repo.commit_file("b.py", "BETA\n", "b")
    assert review(gp, monkeypatch, "y\ny\nq\n") == 0
    git_repo.commit_file("a.py", "ALPHA TWO\n", "update a")
    git_repo.commit_file("c.py", "GAMMA\n", "new c")
    git_repo.commit_file("d.py", "DELTA\n", "new d")
    git_repo.commit_file("b.py", "BETA TWO\n", "update b")
    capsys.readouterr()

    assert review(gp, monkeypatch, "y\ny\nq\n") == 0

    out = capsys.readouterr().out
    assert out.index("GAMMA") < out.index("DELTA") < out.index("ALPHA TWO")
    assert "BETA TWO" not in out

    assert review(gp, monkeypatch, "y\nq\n") == 0

    out = capsys.readouterr().out
    assert out.index("ALPHA TWO") < out.index("BETA TWO")


def test_stale_approval_shows_diff_from_approved_version(
    gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A changed HEAD file is shown as a diff against the approved blob."""
    git_repo.commit_file("a.py", "shared\nold line\n", "a")
    assert review(gp, monkeypatch, "y\nq\n") == 0
    capsys.readouterr()

    git_repo.commit_file("a.py", "shared\nnew line\n", "a changed")
    assert review(gp, monkeypatch, "q\n") == 0

    out = capsys.readouterr().out
    assert "new file mode" not in out
    assert "-old line" in out
    assert "+new line" in out
    assert "approved old version" in out


def test_push_publishes_only_approved_files_in_one_commit(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    """Pushing creates one sanitized commit containing only approved paths."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "PRIVATE SUBJECT")
    git_repo.commit_file("b.txt", "beta\n", "PRIVATE SUBJECT 2")
    git_repo.commit_file("secret.txt", "do not publish\n", "PRIVATE SECRET")
    private_head = git_repo.rev_parse()
    secret_blob = git_repo.output("rev-parse", "HEAD:secret.txt")
    assert gp.main(["init", str(remote)]) == 0

    assert review(gp, monkeypatch, "y\ny\np\nq\n") == 0

    out = capsys.readouterr().out
    assert "published 2 file(s)" in out
    assert bare_output(remote, "rev-list", "--count", "refs/heads/main") == "1"
    assert bare_output(remote, "log", "-1", "--format=%s", "refs/heads/main") == ("Publish approved files")
    assert bare_output(remote, "log", "-1", "--format=%an", "refs/heads/main") == ("git publish")
    assert bare_output(remote, "ls-tree", "-r", "--name-only", "refs/heads/main").splitlines() == [
        "a.txt",
        "b.txt",
    ]
    assert "PRIVATE" not in bare_output(remote, "log", "--format=%B", "--all")
    # Private commits and the unapproved file are not in the public object store.
    assert bare_git(remote, "cat-file", "-e", private_head).returncode != 0
    assert bare_git(remote, "cat-file", "-e", secret_blob).returncode != 0
    assert state_rows(gp, git_repo, "SELECT path FROM published ORDER BY path") == [
        ("a.txt",),
        ("b.txt",),
    ]


def test_each_push_batch_is_one_commit_and_updates_published_files(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later review batch adds a second commit without rewriting the first."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert gp.main(["init", str(remote)]) == 0
    assert review(gp, monkeypatch, "y\np\nq\n") == 0
    first = bare_output(remote, "rev-parse", "refs/heads/main")

    git_repo.commit_file("b.txt", "beta\n", "b")
    assert review(gp, monkeypatch, "y\np\nq\n") == 0

    assert bare_output(remote, "rev-list", "--count", "refs/heads/main") == "2"
    assert bare_output(remote, "rev-parse", "refs/heads/main~1") == first
    assert bare_output(remote, "ls-tree", "-r", "--name-only", "refs/heads/main").splitlines() == [
        "a.txt",
        "b.txt",
    ]


def test_reapproving_changed_content_updates_public_file(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Approving a new HEAD blob publishes an update on top of the old one."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "old\n", "a")
    assert gp.main(["init", str(remote)]) == 0
    assert review(gp, monkeypatch, "y\np\nq\n") == 0

    git_repo.commit_file("a.txt", "new\n", "a changed")
    assert review(gp, monkeypatch, "y\np\nq\n") == 0

    assert bare_output(remote, "show", "refs/heads/main:a.txt") == "new"
    assert bare_output(remote, "show", "refs/heads/main~1:a.txt") == "old"


def test_unapproving_removes_file_from_public_on_next_push(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """u drops approval and the next batch deletes the published path."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "a")
    private_head = git_repo.rev_parse()
    assert gp.main(["init", str(remote)]) == 0
    assert review(gp, monkeypatch, "y\np\nq\n") == 0

    assert review(gp, monkeypatch, "u\np\nq\n") == 0

    assert bare_output(remote, "ls-tree", "-r", "--name-only", "refs/heads/main") == ""
    assert bare_output(remote, "rev-list", "--count", "refs/heads/main") == "2"
    assert state_rows(gp, git_repo, "SELECT path FROM approved") == []
    assert state_rows(gp, git_repo, "SELECT path FROM published") == []
    # Unapproving only changes the public snapshot; the private repo is untouched.
    assert git_repo.file("a.txt").read_text() == "alpha\n"
    assert git_repo.rev_parse() == private_head
    assert git_repo.output("status", "--porcelain") == ""


def test_dry_run_saves_no_approvals_and_pushes_nothing(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dry review does not change state or the public remote."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert gp.main(["init", str(remote)]) == 0

    assert review(gp, monkeypatch, "y\np\nq\n", "--dry-run") == 0

    assert state_rows(gp, git_repo, "SELECT path FROM approved") == []
    assert bare_git(remote, "rev-parse", "--verify", "refs/heads/main").returncode != 0


def test_push_dry_run_prints_plan_without_pushing(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    """git publish push --dry-run reports what it would publish."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert gp.main(["init", str(remote)]) == 0
    assert review(gp, monkeypatch, "y\nq\n") == 0
    capsys.readouterr()

    assert gp.main(["push", "--dry-run"]) == 0

    out = capsys.readouterr().out
    assert "would publish" in out.lower()
    assert bare_git(remote, "rev-parse", "--verify", "refs/heads/main").returncode != 0


def test_push_requires_a_configured_remote(gp, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    """Pushing without a public remote explains how to add one."""
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert review(gp, monkeypatch, "y\nq\n") == 0

    assert gp.main(["push"]) != 0

    err = capsys.readouterr().err
    assert "public remote" in err.lower()


def test_remote_flags_select_target_branch_and_remote(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--remote and --branch choose where a push lands."""
    first = make_remote(git_repo, tmp_path, "first.git")
    second = make_remote(git_repo, tmp_path, "second.git")
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert gp.main(["init", str(first)]) == 0
    assert gp.main(["remote", "add", "other", str(second), "--branch", "main"]) == 0

    assert review(gp, monkeypatch, "y\nq\n") == 0
    assert gp.main(["push", "--remote", "other", "--branch", "side"]) == 0

    assert bare_git(first, "rev-parse", "--verify", "refs/heads/main").returncode != 0
    assert bare_output(second, "show", "refs/heads/side:a.txt") == "alpha"


def test_doctor_flags_shared_private_and_public_remote_and_alternates(
    gp, git_repo: GitRepo, tmp_path: Path, capsys
) -> None:
    """doctor reports a private remote pointing at public and object alternates."""
    remote = make_remote(git_repo, tmp_path)
    assert gp.main(["init", str(remote)]) == 0
    git_repo.run_git("remote", "add", "origin", str(remote))
    alternates = gp.public_repo_path(git_repo.path) / "objects" / "info" / "alternates"
    alternates.parent.mkdir(parents=True, exist_ok=True)
    alternates.write_text(str(git_repo.git_dir() / "objects") + "\n")

    assert gp.main(["doctor"]) != 0

    out = capsys.readouterr().out
    assert "private" in out.lower()
    assert "alternates" in out.lower()


def test_status_reports_pending_and_published_state(
    gp,
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    """status shows remotes and approved/published/pending counts."""
    remote = make_remote(git_repo, tmp_path)
    git_repo.commit_file("a.txt", "alpha\n", "a")
    assert gp.main(["init", str(remote)]) == 0
    assert review(gp, monkeypatch, "y\nq\n") == 0
    capsys.readouterr()

    assert gp.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "approved" in out
    assert "pending" in out
    assert "origin" in out

    assert gp.main(["push"]) == 0
    capsys.readouterr()
    assert gp.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "pending: 0" in out.lower() or "0 pending" in out.lower()
