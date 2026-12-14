#!/usr/bin/env pytest
"""Tests for git-audit."""

from __future__ import annotations

import io
import json
import sys

import pytest

from conftest import GitRepo


@pytest.fixture
def ga(load_script):
    """Load the git-audit script as a module."""
    return load_script("git-audit", "git_audit")


def review(ga, monkeypatch: pytest.MonkeyPatch, keys: str, *args: str) -> int:
    """Run git-audit's main with *keys* as the scripted stdin."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(keys))
    return ga.main(list(args))


def audit_seen(ga, repo: GitRepo) -> dict[str, str]:
    """Return the saved audit seen map for *repo*."""
    path = ga.seen_path(repo.path)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["seen"]


def test_audit_reviews_code_files_as_full_file_additions(
    ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An audit works without an upstream and shows each code file in full."""
    git_repo.commit_file("src/app.py", "print('hello')\n", "python")
    git_repo.commit_file("bin/run", "#!/usr/bin/env sh\necho hi\n", "script")
    git_repo.commit_file("assets/logo.svg", "<svg>logo</svg>\n", "svg")
    git_repo.commit_file("docs/README.md", "# documentation\n", "docs")
    git_repo.commit_file("data/config.json", '{"key": "value"}\n', "json")
    git_repo.commit_file("data/blob.bin", b"\x00\x01\x02", "binary")
    git_repo.file("src/link.py").symlink_to("app.py")
    git_repo.run_git("add", "--", "src/link.py")
    git_repo.run_git("commit", "-m", "symlink")
    head = git_repo.rev_parse()

    assert review(ga, monkeypatch, "y\ny\n") == 0

    out = capsys.readouterr().out
    assert "print('hello')" in out
    assert "echo hi" in out
    assert "new file mode" in out
    assert "src/app.py" in out
    assert "bin/run" in out
    assert "logo.svg" not in out
    assert "<svg>" not in out
    assert "documentation" not in out
    assert "config.json" not in out
    assert "blob.bin" not in out
    assert "link.py" not in out
    assert audit_seen(ga, git_repo) == {
        "src/app.py": git_repo.output("rev-parse", "HEAD:src/app.py"),
        "bin/run": git_repo.output("rev-parse", "HEAD:bin/run"),
    }
    assert git_repo.rev_parse() == head
    assert git_repo.output("status", "--porcelain") == ""
    assert (
        git_repo.output("for-each-ref", "--format=%(refname)", "refs/git-review/") == ""
    )


def test_audit_remembers_seen_files_and_rechecks_changed_content(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Seen files are skipped until their content at HEAD changes."""
    git_repo.commit_file("a.py", "one\n", "a")
    git_repo.commit_file("b.py", "two\n", "b")

    assert review(ga, monkeypatch, "y\nq\n") == 0
    first = capsys.readouterr().out
    assert "one" in first
    assert set(audit_seen(ga, git_repo)) == {"a.py"}

    assert review(ga, monkeypatch, "y\nq\n") == 0
    second = capsys.readouterr().out
    assert "two" in second
    assert "one" not in second
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py"}

    assert review(ga, monkeypatch, "") == 0
    third = capsys.readouterr().out
    assert "already seen" in third

    git_repo.commit_file("a.py", "one changed\n", "a changed")
    assert review(ga, monkeypatch, "y\n") == 0
    fourth = capsys.readouterr().out
    assert "one changed" in fourth
    assert "two" not in fourth
    assert audit_seen(ga, git_repo)["a.py"] == git_repo.output("rev-parse", "HEAD:a.py")


def test_audit_dry_run_saves_no_seen_files(
    ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry audit leaves the seen state untouched."""
    git_repo.commit_file("a.py", "a\n", "a")

    assert review(ga, monkeypatch, "y\n", "--dry-run") == 0

    assert not ga.seen_path(git_repo.path).exists()


def test_audit_u_marks_a_seen_file_unseen(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Navigating back to a seen file and pressing u makes it pending again."""
    git_repo.commit_file("a.py", "alpha\n", "a")
    git_repo.commit_file("b.py", "beta\n", "b")

    assert review(ga, monkeypatch, "y\nq\n") == 0
    assert set(audit_seen(ga, git_repo)) == {"a.py"}
    capsys.readouterr()

    assert review(ga, monkeypatch, "[\nu\nq\n") == 0
    assert audit_seen(ga, git_repo) == {}
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n") == 0
    assert "alpha" in capsys.readouterr().out
    assert audit_seen(ga, git_repo) == {}


def test_audit_does_not_commit_staged_work(
    ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auditing reviews HEAD without committing or changing staged changes."""
    git_repo.commit_file("a.py", "committed\n", "a")
    git_repo.file("a.py").write_text("staged\n")
    git_repo.run_git("add", "--", "a.py")
    head = git_repo.rev_parse()

    assert review(ga, monkeypatch, "q\n") == 0

    assert git_repo.rev_parse() == head
    assert git_repo.output("diff", "--cached", "--name-only") == "a.py"
    assert git_repo.output("show", "HEAD:a.py") == "committed"
