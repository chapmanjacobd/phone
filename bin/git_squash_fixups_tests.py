#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for git-squash-fixups."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("git-squash-fixups")
_LOADER = importlib.machinery.SourceFileLoader("git_squash_fixups", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_squash_fixups", _LOADER)
assert _SPEC is not None
sq = importlib.util.module_from_spec(_SPEC)
sys.modules["git_squash_fixups"] = sq
_LOADER.exec_module(sq)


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
    """Resolve *revision* to a full SHA."""
    return run_git(repo, "rev-parse", revision).stdout.strip()


def commit_files(repo: Path, message: str, files: dict[str, str]) -> str:
    """Write *files*, commit them, and return the new SHA."""
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-m", message)
    return rev_parse(repo, "HEAD")


def show(repo: Path, revision: str, path: str) -> str:
    """Return *path* as it exists in *revision*."""
    return run_git(repo, "show", f"{revision}:{path}").stdout


def log_subjects(repo: Path, revision_range: str) -> list[str]:
    """Return subjects in *revision_range*, oldest first."""
    output = run_git(repo, "log", "--format=%s", "--reverse", revision_range).stdout
    return output.splitlines()


def backup_refs(repo: Path) -> list[str]:
    """Return backup branch names created by git-squash-fixups."""
    output = run_git(
        repo,
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads/backup/squash-fixups-*",
    ).stdout
    return output.split()


def is_file(repo: Path, revision: str, path: str) -> bool:
    """Return whether *path* exists in *revision*."""
    result = run_git(repo, "cat-file", "-e", f"{revision}:{path}", check=False)
    return result.returncode == 0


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
    run_git(tmp_path, "config", "commit.gpgsign", "false")
    return tmp_path


README_BASE = """\
# Project

## Feature A

A base.

## Feature B

B base.
"""

README_A = """\
# Project

## Feature A

A works.

## Feature B

B base.
"""

README_B = """\
# Project

## Feature A

A works.

## Feature B

B works.
"""

README_A_FIXED = """\
# Project

## Feature A

A works better.

## Feature B

B works.
"""

README_B_FIXED = """\
# Project

## Feature A

A works better.

## Feature B

B works even better.
"""

README_B_EVEN = """\
# Project

## Feature A

A works.

## Feature B

B works even better.
"""


def two_group_repo(
    repo: Path,
) -> tuple[str, str, str, str, str, str, str]:
    """Create two features plus a fixup whose hunk belongs to the other one."""
    base = commit_files(repo, "base", {"README.md": README_BASE})
    feature_a = commit_files(repo, "feature a", {"a.txt": "a\n", "README.md": README_A})
    feature_b = commit_files(repo, "feature b", {"b.txt": "b\n", "README.md": README_B})
    unrelated = commit_files(repo, "unrelated", {"unrelated.txt": "u\n"})
    fixup_a = commit_files(
        repo, "fixup! feature a", {"a.txt": "a fixed\n", "README.md": README_A_FIXED}
    )
    mixed = commit_files(
        repo, "fixup! feature a", {"a.txt": "a final\n", "README.md": README_B_FIXED}
    )
    fixup_b = commit_files(repo, "fixup! feature b", {"b.txt": "b fixed\n"})
    return base, feature_a, feature_b, unrelated, fixup_a, mixed, fixup_b


def test_build_plan_routes_mixed_hunk_to_other_group(repo: Path) -> None:
    """A fixup hunk under the other feature's heading moves to that group."""
    base, feature_a, feature_b, _unrelated, _fixup_a, mixed, _fixup_b = two_group_repo(
        repo
    )

    plan = sq.build_plan(base)

    assert [plan.groups[sha].target.subject for sha in plan.group_order] == [
        "feature a",
        "feature b",
    ]
    readme = next(
        hunk
        for hunk in plan.hunks
        if hunk.commit.sha == mixed and hunk.path == "README.md"
    )
    assert readme.stated_group == feature_a
    assert readme.owner_group == feature_b
    assert "heading" in readme.reason or "blame" in readme.reason

    a_file = next(
        hunk for hunk in plan.hunks if hunk.commit.sha == mixed and hunk.path == "a.txt"
    )
    assert a_file.stated_group == feature_a
    assert a_file.owner_group == feature_a
    assert [
        hunk.index for hunk in plan.hunks if hunk.owner_group != hunk.stated_group
    ] == [readme.index]


def test_dry_run_reports_misplaced_hunk_and_changes_nothing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default mode prints the ownership table and leaves history alone."""
    base, *_ = two_group_repo(repo)
    head = rev_parse(repo, "HEAD")

    assert sq.main([base, "--dry-run"]) == 0

    output = capsys.readouterr().out
    assert "MOVE" in output
    assert "misplaced" in output
    assert rev_parse(repo, "HEAD") == head
    assert backup_refs(repo) == []


def test_apply_collapses_groups_and_keeps_commits_pure(repo: Path) -> None:
    """The rewrite folds each group, moves the foreign hunk, and keeps the tree."""
    base, _feature_a, _feature_b, _unrelated, _fixup_a, _mixed, _fixup_b = (
        two_group_repo(repo)
    )
    original_head = rev_parse(repo, "HEAD")
    original_tree = rev_parse(repo, "HEAD^{tree}")

    assert sq.main([base, "--apply", "--yes", "--sign=none"]) == 0

    assert rev_parse(repo, "HEAD^{tree}") == original_tree
    assert log_subjects(repo, f"{base}..HEAD") == [
        "unrelated",
        "feature a",
        "feature b",
    ]

    feature_a = rev_parse(repo, "HEAD~1")
    feature_b = rev_parse(repo, "HEAD")
    assert show(repo, feature_a, "a.txt") == "a final\n"
    assert "A works better." in show(repo, feature_a, "README.md")
    assert "B works even better." not in show(repo, feature_a, "README.md")
    assert not is_file(repo, feature_a, "b.txt")

    assert show(repo, feature_b, "b.txt") == "b fixed\n"
    assert "B works even better." in show(repo, feature_b, "README.md")

    refs = backup_refs(repo)
    assert len(refs) == 1
    assert rev_parse(repo, refs[0]) == original_head


def test_apply_keeps_a_mode_only_fixup(repo: Path) -> None:
    """A fixup with no text hunks still has a group and must be applied."""
    base = commit_files(repo, "base", {"README.md": README_BASE})
    commit_files(repo, "feature a", {"a.txt": "a\n"})
    commit_files(repo, "feature b", {"b.txt": "b\n"})
    (repo / "b.txt").chmod(0o755)
    run_git(repo, "add", "b.txt")
    run_git(repo, "commit", "-m", "fixup! feature b")

    assert sq.main([base, "--apply", "--yes", "--sign=none"]) == 0
    assert log_subjects(repo, f"{base}..HEAD") == ["feature a", "feature b"]


def test_apply_without_misplaced_hunks_still_squashes(repo: Path) -> None:
    """Ordinary fixups collapse without needing any hunk reassignment."""
    base = commit_files(repo, "base", {"README.md": README_BASE})
    commit_files(repo, "feature a", {"a.txt": "a\n", "README.md": README_A})
    commit_files(repo, "feature b", {"b.txt": "b\n", "README.md": README_B})
    commit_files(repo, "fixup! feature a", {"a.txt": "a fixed\n"})
    commit_files(repo, "fixup! feature b", {"b.txt": "b fixed\n"})
    original_tree = rev_parse(repo, "HEAD^{tree}")

    assert sq.main([base, "--apply", "--yes", "--sign=none"]) == 0

    assert rev_parse(repo, "HEAD^{tree}") == original_tree
    assert log_subjects(repo, f"{base}..HEAD") == ["feature a", "feature b"]


def test_render_todo_lists_all_hunks_and_groups(repo: Path) -> None:
    """The editor file has one assignment line per hunk and a group legend."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)

    text = sq.render_todo(plan)
    lines = text.splitlines()

    for group in plan.groups.values():
        assert any(
            line.startswith(f"#   {group.label}  {group.target.short}")
            for line in lines
        )
    for hunk in plan.hunks:
        assert f"{plan.hunk_label(hunk)} {plan.group_label(hunk.owner_group)}" in lines
    assert "# Change <group> to reassign the hunk." in lines


def test_edit_assignments_reassigns_hunk(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Editing the group token in the todo changes the hunk's owner."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)
    hunk = next(hunk for hunk in plan.hunks if hunk.owner_group != hunk.stated_group)
    other = next(sha for sha in plan.groups if sha != hunk.owner_group)
    old_label = plan.group_label(hunk.owner_group)
    new_label = plan.group_label(other)

    def editor(path: Path) -> None:
        text = path.read_text()
        path.write_text(
            text.replace(
                f"{plan.hunk_label(hunk)} {old_label}",
                f"{plan.hunk_label(hunk)} {new_label}",
            )
        )

    monkeypatch.setattr(sq, "open_editor", editor)

    assert sq.edit_assignments(plan) is True
    assert hunk.owner_group == other


def test_edit_assignments_aborts_on_empty_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty todo aborts without changing the plan."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)
    before = [(hunk, hunk.owner_group) for hunk in plan.hunks]
    monkeypatch.setattr(sq, "open_editor", lambda path: path.write_text(""))

    assert sq.edit_assignments(plan) is False
    assert [(hunk, hunk.owner_group) for hunk in plan.hunks] == before


def test_edit_assignments_rejects_missing_hunk(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting one hunk line is reported instead of silently keeping it."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)
    first = plan.hunks[0]

    def editor(path: Path) -> None:
        lines = path.read_text().splitlines()
        kept = [
            line for line in lines if not line.startswith(f"{plan.hunk_label(first)} ")
        ]
        path.write_text("\n".join(kept) + "\n")

    monkeypatch.setattr(sq, "open_editor", editor)

    with pytest.raises(sq.SquashError, match="missing"):
        sq.edit_assignments(plan)


def test_edit_assignments_rejects_unknown_group(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unknown group label stops before history is rewritten."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)
    first = plan.hunks[0]
    label = plan.hunk_label(first)

    def editor(path: Path) -> None:
        text = path.read_text()
        path.write_text(
            text.replace(
                f"{label} {plan.group_label(first.owner_group)}",
                f"{label} g99",
            )
        )

    monkeypatch.setattr(sq, "open_editor", editor)

    with pytest.raises(sq.SquashError, match="unknown group"):
        sq.edit_assignments(plan)


def test_edit_assignments_propagates_editor_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An editor failure is an error, not a silent abort."""
    base, *_ = two_group_repo(repo)
    plan = sq.build_plan(base)

    def fail(path: Path) -> None:
        raise sq.SquashError("editor failed")

    monkeypatch.setattr(sq, "open_editor", fail)

    with pytest.raises(sq.SquashError, match="editor failed"):
        sq.edit_assignments(plan)


def test_interactive_apply_uses_assignment(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI rebuilds history using the owner chosen in the editor."""
    base = commit_files(repo, "base", {"shared.txt": "one\ntwo\n"})
    commit_files(repo, "feature a", {"shared.txt": "one\ntwo\nthree\n"})
    commit_files(repo, "feature b", {"b.txt": "b\n"})
    commit_files(repo, "fixup! feature a", {"shared.txt": "one\ntwo\nthree\nfive\n"})
    commit_files(repo, "fixup! feature b", {"b.txt": "b fixed\n"})
    original_tree = rev_parse(repo, "HEAD^{tree}")

    plan = sq.build_plan(base)
    hunk = plan.hunks[0]
    feature_b_group = next(
        group for group in plan.groups.values() if group.target.subject == "feature b"
    )
    assert hunk.owner_group != feature_b_group.target.sha
    label = plan.hunk_label(hunk)
    old_label = plan.group_label(hunk.owner_group)

    def editor(path: Path) -> None:
        text = path.read_text()
        path.write_text(
            text.replace(
                f"{label} {old_label}",
                f"{label} {feature_b_group.label}",
            )
        )

    monkeypatch.setattr(sq, "open_editor", editor)
    monkeypatch.setattr(sys, "stdin", _Terminal(""))

    assert sq.main([base, "--interactive", "--sign=none"]) == 0

    assert rev_parse(repo, "HEAD^{tree}") == original_tree
    assert log_subjects(repo, f"{base}..HEAD") == ["feature a", "feature b"]
    feature_a = rev_parse(repo, "HEAD~1")
    feature_b = rev_parse(repo, "HEAD")
    assert show(repo, feature_a, "shared.txt") == "one\ntwo\nthree\n"
    assert show(repo, feature_b, "shared.txt") == "one\ntwo\nthree\nfive\n"


def test_interactive_abort_leaves_history_alone(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Emptying the todo file aborts the rewrite."""
    base, *_ = two_group_repo(repo)
    head = rev_parse(repo, "HEAD")
    monkeypatch.setattr(sys, "stdin", _Terminal(""))
    monkeypatch.setattr(sq, "open_editor", lambda path: path.write_text(""))

    assert sq.main([base, "--interactive"]) == 0

    assert rev_parse(repo, "HEAD") == head
    assert backup_refs(repo) == []


def test_open_editor_uses_git_editor(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The editor comes from GIT_EDITOR, like git's own commands."""
    script = repo / "editor.sh"
    script.write_text('#!/bin/sh\nprintf "edited\\n" >> "$1"\n')
    script.chmod(0o755)
    monkeypatch.setenv("GIT_EDITOR", str(script))
    path = repo / "todo.txt"
    path.write_text("original\n")

    sq.open_editor(path)

    assert path.read_text() == "original\nedited\n"


def test_open_editor_failure_aborts(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing editor reports the status without changing history."""
    script = repo / "editor.sh"
    script.write_text("#!/bin/sh\nexit 1\n")
    script.chmod(0o755)
    monkeypatch.setenv("GIT_EDITOR", str(script))

    with pytest.raises(sq.SquashError, match="editor exited"):
        sq.open_editor(repo / "todo.txt")


def test_new_file_blocks_hunk_reassignment(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new file in a fixup that needs splitting is refused clearly."""
    base = commit_files(repo, "base", {"README.md": README_BASE})
    commit_files(repo, "feature a", {"a.txt": "a\n", "README.md": README_A})
    commit_files(repo, "feature b", {"b.txt": "b\n", "README.md": README_B})
    commit_files(repo, "fixup! feature b", {"b.txt": "b fixed\n"})
    commit_files(
        repo,
        "fixup! feature a",
        {"c.txt": "c\n", "README.md": README_B_EVEN},
    )
    head = rev_parse(repo, "HEAD")

    assert sq.main([base, "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "warning:" in output
    assert "not supported" in output

    assert sq.main([base, "--apply", "--yes", "--sign=none"]) == 1
    assert "not supported" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == head


def test_no_fixups_is_a_noop(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A range without fixups prints a message and does nothing."""
    base = commit_files(repo, "base", {"file.txt": "base\n"})
    head = commit_files(repo, "later", {"file.txt": "later\n"})

    assert sq.main([base]) == 0

    assert "No fixup! commits" in capsys.readouterr().out
    assert rev_parse(repo, "HEAD") == head


def test_dirty_worktree_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A rewrite requires a clean worktree."""
    base, *_ = two_group_repo(repo)
    head = rev_parse(repo, "HEAD")
    (repo / "unrelated.txt").write_text("changed\n")

    assert sq.main([base, "--apply", "--yes", "--sign=none"]) == 1

    assert "worktree" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == head


def test_merge_history_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Merge commits are not rewritten."""
    base = commit_files(repo, "base", {"file.txt": "base\n"})
    run_git(repo, "checkout", "-q", "-b", "side")
    commit_files(repo, "side", {"side.txt": "side\n"})
    run_git(repo, "checkout", "-q", "main")
    commit_files(repo, "main", {"main.txt": "main\n"})
    run_git(repo, "merge", "--no-ff", "-m", "merge side", "side")
    head = rev_parse(repo, "HEAD")

    assert sq.main([base, "--dry-run"]) == 1

    assert "linear" in capsys.readouterr().err or "merge" in capsys.readouterr().err
    assert rev_parse(repo, "HEAD") == head


def test_target_outside_range_is_reported(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fixup whose target is below the base asks for a lower base."""
    _base, feature_a, _feature_b, *_ = two_group_repo(repo)
    head = rev_parse(repo, "HEAD")

    assert sq.main([feature_a, "--dry-run"]) == 1

    error = capsys.readouterr().err
    assert "pass a lower BASE" in error
    assert rev_parse(repo, "HEAD") == head


def test_no_upstream_without_base_is_reported(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default base needs an upstream."""
    commit_files(repo, "base", {"file.txt": "base\n"})
    run_git(repo, "checkout", "-q", "-b", "other")

    assert sq.main([]) == 1

    assert "upstream" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("mode", "signed", "expected"),
    [
        ("auto", True, True),
        ("auto", False, False),
        ("all", False, True),
        ("all", True, True),
        ("none", True, False),
        ("none", False, False),
    ],
)
def test_should_sign(mode: str, signed: bool, expected: bool) -> None:
    """auto follows the original signature; all and none override it."""
    commit = sq.Commit(
        sha="a" * 40,
        tree="b" * 40,
        parents=(),
        author_name="A",
        author_email="a@example.com",
        author_date="1700000000 +0000",
        committer_name="C",
        committer_email="c@example.com",
        committer_date="1700000000 +0000",
        message="subject\n",
        signed=signed,
    )

    assert sq.should_sign(commit, mode) is expected


def test_should_sign_group_follows_any_member() -> None:
    """A group is signed in auto mode when its target or any fixup was signed."""
    target = sq.Commit(
        sha="a" * 40,
        tree="b" * 40,
        parents=(),
        author_name="A",
        author_email="a@example.com",
        author_date="1700000000 +0000",
        committer_name="C",
        committer_email="c@example.com",
        committer_date="1700000000 +0000",
        message="subject\n",
        signed=False,
    )
    fixup = sq.Commit(
        sha="c" * 40,
        tree="d" * 40,
        parents=(),
        author_name="A",
        author_email="a@example.com",
        author_date="1700000000 +0000",
        committer_name="C",
        committer_email="c@example.com",
        committer_date="1700000000 +0000",
        message="fixup! subject\n",
        signed=True,
    )

    assert sq.should_sign_group(sq.Group(target=target, fixups=[fixup]), "auto")
    assert not sq.should_sign_group(sq.Group(target=target), "auto")
    assert sq.should_sign_group(sq.Group(target=target), "all")
    assert not sq.should_sign_group(sq.Group(target=target, fixups=[fixup]), "none")


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], "auto"),
        (["--sign"], "all"),
        (["--sign=auto"], "auto"),
        (["--sign=none"], "none"),
        (["--no-sign"], "none"),
    ],
)
def test_sign_flag_parsing(argv: list[str], expected: str) -> None:
    """The signing flags map to the documented modes."""
    args = sq.build_parser().parse_args(argv)
    assert args.sign == expected


def test_change_old_line_points_at_the_first_changed_line() -> None:
    """A hunk with leading context reports the line that actually changed."""
    hunk = sq.Hunk(
        commit=sq.Commit(
            sha="a" * 40,
            tree="b" * 40,
            parents=(),
            author_name="A",
            author_email="a@example.com",
            author_date="1700000000 +0000",
            committer_name="C",
            committer_email="c@example.com",
            committer_date="1700000000 +0000",
            message="subject\n",
            signed=False,
        ),
        path="README.md",
        file_header="",
        header="@@ -7,7 +7,7 @@\n",
        body=" heading\n context\n-old\n+new\n context\n",
        old_start=7,
        old_len=7,
        new_start=7,
        new_len=7,
    )

    assert hunk.change_old_line == 9
