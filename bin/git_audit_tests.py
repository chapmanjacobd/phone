#!/usr/bin/env pytest
"""Tests for git-audit."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
from pathlib import Path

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
    with sqlite3.connect(path) as conn:
        return dict(conn.execute("SELECT path, oid FROM seen"))


def test_legacy_json_seen_state_is_migrated(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An old seen.json file is imported into SQLite and removed."""
    git_repo.commit_file("a.py", "a\n", "a")
    oid = git_repo.output("rev-parse", "HEAD:a.py")
    legacy = git_repo.git_dir() / "git-audit" / "seen.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps({"version": 1, "seen": {"a.py": oid}}))

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    assert "already seen" in capsys.readouterr().out
    assert audit_seen(ga, git_repo) == {"a.py": oid}
    assert not legacy.exists()


def test_seen_state_is_a_sqlite_database(ga, git_repo: GitRepo, monkeypatch) -> None:
    """Audit state lives in SQLite rather than a JSON file."""
    git_repo.commit_file("a.py", "a\n", "a")

    assert review(ga, monkeypatch, "y\n", "--one-file") == 0

    path = ga.seen_path(git_repo.path)
    assert path.name == "state.sqlite"
    assert path.read_bytes().startswith(b"SQLite format 3\0")


def test_audit_reviews_code_files_as_full_file_additions(
    ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An audit works without an upstream and shows each code file in full."""
    git_repo.commit_file("src/app.py", "print('hello')\n", "python")
    git_repo.commit_file("bin/run", "#!/usr/bin/env sh\necho hi\n", "script")
    git_repo.commit_file("assets/logo.svg", "<svg>logo</svg>\n", "svg")
    git_repo.commit_file("static/app.min.js", "MINIFIED_JS\n", "minified")
    git_repo.commit_file("docs/README.md", "# documentation\n", "docs")
    git_repo.commit_file("data/config.json", '{"key": "value"}\n', "json")
    git_repo.commit_file("data/blob.bin", b"\x00\x01\x02", "binary")
    git_repo.file("src/link.py").symlink_to("app.py")
    git_repo.run_git("add", "--", "src/link.py")
    git_repo.run_git("commit", "-m", "symlink")
    head = git_repo.rev_parse()

    assert review(ga, monkeypatch, "y\ny\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "print('hello')" in out
    assert "echo hi" in out
    assert "new file mode" in out
    assert "src/app.py" in out
    assert "bin/run" in out
    assert "logo.svg" not in out
    assert "<svg>" not in out
    assert "app.min.js" not in out
    assert "MINIFIED_JS" not in out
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
    assert git_repo.output("for-each-ref", "--format=%(refname)", "refs/git-review/") == ""


def test_audit_honors_review_ignore_config(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The shared review-ignore config excludes matching code files."""
    git_repo.commit_file("src/app.py", "ALPHA_CODE\n", "app")
    git_repo.commit_file("src/other.js", "BETA_CODE\n", "other")
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "review-ignore"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("*.py\n", encoding="utf-8")

    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    out = capsys.readouterr().out
    assert "BETA_CODE" in out
    assert "ALPHA_CODE" not in out


def test_audit_honors_negated_review_ignore_patterns(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Negated review-ignore globs re-include files for auditing."""
    git_repo.commit_file("src/app.py", "ALPHA_CODE\n", "app")
    git_repo.commit_file("plans/spec.py", "PLAN_CODE\n", "plan")
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "review-ignore"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("*.py\n!plans/*\n!*/plans/*\n", encoding="utf-8")

    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    out = capsys.readouterr().out
    assert "PLAN_CODE" in out
    assert "ALPHA_CODE" not in out


def test_audit_remembers_seen_files_and_rechecks_changed_content(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Seen files are skipped until their content at HEAD changes."""
    git_repo.commit_file("a.py", "one\n", "a")
    git_repo.commit_file("b.py", "two\n", "b")

    assert review(ga, monkeypatch, "y\nq\n", "--one-file") == 0
    first = capsys.readouterr().out
    assert "one" in first
    assert set(audit_seen(ga, git_repo)) == {"a.py"}

    assert review(ga, monkeypatch, "y\nq\n", "--one-file") == 0
    second = capsys.readouterr().out
    assert "two" in second
    assert "one" not in second
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py"}

    assert review(ga, monkeypatch, "", "--one-file") == 0
    third = capsys.readouterr().out
    assert "already seen" in third

    git_repo.commit_file("a.py", "one changed\n", "a changed")
    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    fourth = capsys.readouterr().out
    assert "one changed" in fourth
    assert "two" not in fourth
    assert audit_seen(ga, git_repo)["a.py"] == git_repo.output("rev-parse", "HEAD:a.py")


def test_audit_shows_only_changes_since_the_seen_copy(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A previously seen file shows its new changes instead of the whole file."""
    git_repo.commit_file("a.py", "shared\nold line\n", "a")
    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    capsys.readouterr()

    git_repo.commit_file("a.py", "shared\nnew line\n", "a changed")
    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "new file mode" not in out
    assert "-old line" in out
    assert "+new line" in out
    assert "+shared" not in out


def test_audit_dry_run_saves_no_seen_files(ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dry audit leaves the seen state untouched."""
    git_repo.commit_file("a.py", "a\n", "a")

    assert review(ga, monkeypatch, "y\n", "--dry-run", "--one-file") == 0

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

    assert review(ga, monkeypatch, "y\nq\n", "--one-file") == 0
    assert set(audit_seen(ga, git_repo)) == {"a.py"}
    capsys.readouterr()

    assert review(ga, monkeypatch, "[\nu\nq\n", "--one-file") == 0
    assert audit_seen(ga, git_repo) == {}
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0
    assert "alpha" in capsys.readouterr().out
    assert audit_seen(ga, git_repo) == {}


def test_audit_does_not_commit_staged_work(ga, git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Auditing reviews HEAD without committing or changing staged changes."""
    git_repo.commit_file("a.py", "committed\n", "a")
    git_repo.file("a.py").write_text("staged\n")
    git_repo.run_git("add", "--", "a.py")
    head = git_repo.rev_parse()

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    assert git_repo.rev_parse() == head
    assert git_repo.output("diff", "--cached", "--name-only") == "a.py"
    assert git_repo.output("show", "HEAD:a.py") == "committed"


def test_history_audit_walks_root_to_head(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The default mode reviews changed code commits from root toward HEAD."""
    git_repo.commit_file("a.py", "alpha one\n", "root")
    git_repo.commit_file("assets/logo.svg", "<svg/>\n", "svg")
    git_repo.commit_file("b.py", "beta one\n", "second")
    git_repo.file("a.py").write_text("alpha two\n")
    git_repo.run_git("add", "--", "a.py")
    git_repo.run_git("commit", "-m", "third")
    git_repo.commit_file("docs/README.md", "# docs\n", "docs")

    assert review(ga, monkeypatch, "y\ny\n") == 0

    out = capsys.readouterr().out
    assert "alpha two" in out
    assert "beta one" in out
    assert "alpha one" not in out
    assert out.index("alpha two") < out.index("beta one")
    assert "logo.svg" not in out
    assert "README.md" not in out
    assert audit_seen(ga, git_repo) == {
        "a.py": git_repo.output("rev-parse", "HEAD:a.py"),
        "b.py": git_repo.output("rev-parse", "HEAD:b.py"),
    }


def test_history_audit_shows_only_changes_since_the_seen_copy(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A changed file in history shows its unseen diff, not a full addition."""
    git_repo.commit_file("a.py", "shared\nold line\n", "root")
    assert review(ga, monkeypatch, "y\n") == 0
    capsys.readouterr()

    git_repo.commit_file("a.py", "shared\nnew line\n", "changed")
    assert review(ga, monkeypatch, "q\n") == 0

    out = capsys.readouterr().out
    assert "new file mode" not in out
    assert "-old line" in out
    assert "+new line" in out
    assert "+shared" not in out


def test_history_audit_groups_a_commits_files_in_one_synthetic_commit(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """All unseen files from one commit are shown and marked seen together."""
    git_repo.file("a.py").write_text("alpha latest\n")
    git_repo.file("b.py").write_text("beta latest\n")
    git_repo.run_git("add", "--", "a.py", "b.py")
    git_repo.run_git("commit", "-m", "root")

    assert review(ga, monkeypatch, "y\n") == 0

    out = capsys.readouterr().out
    assert "alpha latest" in out
    assert "beta latest" in out
    assert out.count("new file mode") == 2
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py"}


def test_history_audit_skips_seen_commits_on_resume(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Later runs skip commits whose changed code blobs are already seen."""
    git_repo.commit_file("a.py", "alpha\n", "root")
    git_repo.commit_file("b.py", "beta\n", "second")
    git_repo.commit_file("c.py", "gamma\n", "third")

    assert review(ga, monkeypatch, "y\nq\n") == 0
    assert set(audit_seen(ga, git_repo)) == {"a.py"}
    capsys.readouterr()

    assert review(ga, monkeypatch, "y\nq\n") == 0
    second = capsys.readouterr().out
    assert "alpha" not in second
    assert "beta" in second
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py"}

    assert review(ga, monkeypatch, "y\n") == 0
    third = capsys.readouterr().out
    assert "gamma" in third
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py", "c.py"}

    assert review(ga, monkeypatch, "") == 0
    assert "already seen" in capsys.readouterr().out


def test_history_audit_reverse_starts_at_head(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--reverse reviews HEAD's commit first and walks backward to the root."""
    git_repo.commit_file("a.py", "alpha\n", "root")
    git_repo.commit_file("b.py", "beta\n", "second")
    git_repo.commit_file("c.py", "gamma\n", "third")

    assert review(ga, monkeypatch, "y\ny\ny\n", "--reverse") == 0

    out = capsys.readouterr().out
    assert out.index("gamma") < out.index("beta") < out.index("alpha")
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py", "c.py"}


def test_history_audit_reverse_shows_latest_head_copies(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The HEAD commit's files come first with their latest content."""
    git_repo.commit_file("a.py", "alpha one\n", "root")
    git_repo.commit_file("b.py", "beta\n", "second")
    git_repo.file("a.py").write_text("alpha three\n")
    git_repo.run_git("add", "--", "a.py")
    git_repo.run_git("commit", "-m", "third")

    assert review(ga, monkeypatch, "y\ny\n", "--reverse") == 0

    out = capsys.readouterr().out
    assert "alpha three" in out
    assert "alpha one" not in out
    assert out.index("alpha three") < out.index("beta")
    assert set(audit_seen(ga, git_repo)) == {"a.py", "b.py"}


def test_history_audit_resumes_at_new_files_before_updates(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An earlier update to a seen file waits behind a later new file."""
    git_repo.commit_file("a.py", "alpha one\n", "root")
    assert review(ga, monkeypatch, "y\n") == 0
    git_repo.commit_file("a.py", "alpha two\n", "update")
    git_repo.commit_file("b.py", "beta one\n", "new")
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n") == 0

    out = capsys.readouterr().out
    assert "beta one" in out
    assert "alpha two" not in out


def test_history_audit_advances_to_new_files_before_updates(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Marking a new file seen skips the pending update to be reviewed later."""
    git_repo.commit_file("a.py", "alpha one\n", "root")
    assert review(ga, monkeypatch, "y\n") == 0
    git_repo.commit_file("a.py", "alpha two\n", "update")
    git_repo.commit_file("b.py", "beta one\n", "new b")
    git_repo.commit_file("c.py", "gamma one\n", "new c")
    capsys.readouterr()

    assert review(ga, monkeypatch, "y\nq\n") == 0

    out = capsys.readouterr().out
    assert "gamma one" in out
    assert "alpha two" not in out


def test_one_file_audit_resumes_at_new_files_before_updates(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In --one-file mode a new file sorts ahead of an updated seen file."""
    git_repo.commit_file("a.py", "alpha one\n", "a")
    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    git_repo.commit_file("a.py", "alpha two\n", "update a")
    git_repo.commit_file("b.py", "beta one\n", "b")
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "beta one" in out
    assert "alpha two" not in out


def test_one_file_audit_mixed_seen_unseen_and_updated_files_in_order(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Resume and advance visit all new files before any updated seen file."""
    git_repo.commit_file("a.py", "alpha one\n", "a")
    git_repo.commit_file("b.py", "beta one\n", "b")
    assert review(ga, monkeypatch, "y\ny\n", "--one-file") == 0
    git_repo.commit_file("a.py", "alpha two\n", "update a")
    git_repo.commit_file("c.py", "gamma one\n", "new c")
    git_repo.commit_file("d.py", "delta one\n", "new d")
    git_repo.commit_file("b.py", "beta two\n", "update b")
    capsys.readouterr()

    assert review(ga, monkeypatch, "y\ny\nq\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert out.index("gamma one") < out.index("delta one") < out.index("alpha two")
    assert "beta two" not in out

    assert review(ga, monkeypatch, "y\nq\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert out.index("alpha two") < out.index("beta two")


def test_one_file_audit_resumes_from_migrated_legacy_state(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Legacy entries keep their meaning after import: stale is an update, malformed is new."""
    git_repo.commit_file("a.py", "alpha one\n", "a")
    git_repo.commit_file("b.py", "beta one\n", "b")
    git_repo.commit_file("c.py", "gamma one\n", "c")
    legacy = git_repo.git_dir() / "git-audit" / "seen.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        json.dumps(
            {
                "version": 1,
                "seen": {
                    "a.py": git_repo.output("rev-parse", "HEAD:a.py"),
                    "b.py": 123,
                    "c.py": git_repo.output("rev-parse", "HEAD:c.py"),
                },
            }
        )
    )
    git_repo.commit_file("a.py", "alpha two\n", "update a")
    git_repo.commit_file("d.py", "delta one\n", "new d")
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "beta one" in out
    assert "alpha two" not in out
    assert not legacy.exists()

    assert review(ga, monkeypatch, "y\nq\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "delta one" in out
    assert "alpha two" not in out


def test_existing_sqlite_state_wins_over_leftover_legacy_file(
    ga,
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A leftover legacy file is not re-imported once SQLite state exists."""
    git_repo.commit_file("a.py", "alpha one\n", "a")
    assert review(ga, monkeypatch, "y\n", "--one-file") == 0
    legacy = git_repo.git_dir() / "git-audit" / "seen.json"
    legacy.write_text(json.dumps({"version": 1, "seen": {"a.py": "0" * 40}}))
    capsys.readouterr()

    assert review(ga, monkeypatch, "q\n", "--one-file") == 0

    out = capsys.readouterr().out
    assert "already seen" in out
    assert "alpha one" not in out
