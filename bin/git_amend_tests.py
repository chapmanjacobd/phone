#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-amend."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent


def metadata(repo, revision: str) -> tuple[str, str, str, str]:
    """Return the author name, email, date, and message of *revision*."""
    output = repo.output("show", "-s", "--format=%an%x00%ae%x00%aI%x00%B", revision)
    name, email, date, message = output.split("\x00", 3)
    return name, email, date, message.rstrip("\n")


def backup_refs(repo) -> list[str]:
    """Return backup branch names created by git-amend."""
    output = repo.output(
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads/backup/amend-*",
    )
    return output.split()


def subjects(repo, base: str = "") -> list[str]:
    """Return the commit subjects after *base*, oldest first."""
    revision = f"{base}..HEAD" if base else "HEAD"
    return repo.output("log", "--reverse", "--format=%s", revision).splitlines()


class _Terminal(io.StringIO):
    """A stdin stand-in that reports itself as a terminal."""

    def isatty(self) -> bool:
        """Pretend to be an interactive terminal."""
        return True


@pytest.fixture
def amend(load_script):
    """Load git-amend once for a test."""
    return load_script("git-amend", "git_amend")


@pytest.mark.parametrize("later_count", [0, 1, 2])
def test_amends_a_commit_into_its_parent(amend, git_repo, later_count: int) -> None:
    """The folded commit's tree lands under its parent's message and author."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    parent = git_repo.commit_file("b.txt", "b\n", "parent")
    child = git_repo.commit_file("c.txt", "c\n", "child")
    for index in range(later_count):
        git_repo.commit_file(f"later-{index}.txt", f"{index}\n", f"later {index}")
    old_head = git_repo.rev_parse()
    expected = metadata(git_repo, parent)

    assert amend.main([parent, child, "--yes"]) == 0

    assert subjects(git_repo, base) == ["parent"] + [
        f"later {index}" for index in range(later_count)
    ]
    amended = git_repo.rev_parse(f"HEAD~{later_count}")
    assert git_repo.output("diff", "--stat", child, amended) == ""
    assert git_repo.output("diff", "--stat", old_head, "HEAD") == ""
    assert metadata(git_repo, amended) == expected


def test_default_folds_head_into_its_parent(amend, git_repo) -> None:
    """With no arguments HEAD is folded into its first parent."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    parent = git_repo.commit_file("b.txt", "b\n", "parent")
    child = git_repo.commit_file("c.txt", "c\n", "child")
    expected = metadata(git_repo, parent)

    assert amend.main(["--yes"]) == 0

    assert subjects(git_repo, base) == ["parent"]
    assert git_repo.output("diff", "--stat", child, "HEAD") == ""
    assert metadata(git_repo, "HEAD") == expected


def test_single_positional_names_the_target(amend, git_repo) -> None:
    """A lone argument is the commit to fold into, not the commit to fold."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    target = git_repo.commit_file("b.txt", "b\n", "target")
    source = git_repo.commit_file("c.txt", "c\n", "source")
    expected = metadata(git_repo, target)

    assert amend.main([target, "--yes"]) == 0

    assert subjects(git_repo, base) == ["target"]
    assert git_repo.output("diff", "--stat", source, "HEAD") == ""
    assert metadata(git_repo, "HEAD") == expected


def test_amends_two_commits_at_once(amend, git_repo) -> None:
    """TARGET SOURCE folds every commit between them into TARGET."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    target = git_repo.commit_file("b.txt", "b\n", "target")
    git_repo.commit_file("c.txt", "c\n", "middle")
    source = git_repo.commit_file("d.txt", "d\n", "source")
    git_repo.commit_file("e.txt", "e\n", "later")
    old_head = git_repo.rev_parse()
    expected = metadata(git_repo, target)

    assert amend.main([target, source, "--yes"]) == 0

    assert subjects(git_repo, base) == ["target", "later"]
    assert git_repo.output("diff", "--stat", source, "HEAD^") == ""
    assert git_repo.output("diff", "--stat", old_head, "HEAD") == ""
    assert metadata(git_repo, "HEAD^") == expected
    assert git_repo.rev_parse(backup_refs(git_repo)[0]) == old_head


def test_range_syntax_amends_onto_its_base(amend, git_repo) -> None:
    """BASE..TIP is shorthand for folding TIP into BASE."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    target = git_repo.commit_file("b.txt", "b\n", "target")
    git_repo.commit_file("c.txt", "c\n", "middle")
    source = git_repo.commit_file("d.txt", "d\n", "source")
    expected = metadata(git_repo, target)

    assert amend.main([f"{target}..{source}", "--yes"]) == 0

    assert subjects(git_repo, base) == ["target"]
    assert git_repo.output("diff", "--stat", source, "HEAD") == ""
    assert metadata(git_repo, "HEAD") == expected


def test_explicit_source_replays_later_commits(amend, git_repo) -> None:
    """Amending an older target leaves the commits after the source on top."""
    base = git_repo.commit_file("a.txt", "a\n", "base")
    target = git_repo.commit_file("b.txt", "b\n", "A")
    source = git_repo.commit_file("c.txt", "c\n", "B")
    later = git_repo.commit_file("d.txt", "d\n", "C")
    expected_head = metadata(git_repo, later)

    assert amend.main([target, source, "--yes"]) == 0

    assert subjects(git_repo, base) == ["A", "C"]
    assert git_repo.output("diff", "--stat", source, "HEAD^") == ""
    assert git_repo.output("diff", "--stat", later, "HEAD") == ""
    assert metadata(git_repo, "HEAD") == expected_head
    assert git_repo.rev_parse(backup_refs(git_repo)[0]) == later


def test_amending_older_commit_keeps_parent_multiline_message(amend, git_repo) -> None:
    """The folded commit's changes land under the parent's full message."""
    git_repo.commit_file("a.txt", "a\n", "base")
    parent = git_repo.commit_file(
        "b.txt",
        "b\n",
        "parent subject\n\nbody one\nbody two",
    )
    git_repo.commit_file("c.txt", "c\n", "child")
    expected = metadata(git_repo, parent)

    assert amend.main(["--yes"]) == 0

    assert metadata(git_repo, "HEAD") == expected


def test_root_commit_is_refused(amend, git_repo, capsys) -> None:
    """A root commit has no parent to amend into."""
    git_repo.commit_file("a.txt", "a\n", "root")
    old_head = git_repo.rev_parse()

    assert amend.main(["--yes"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "root commit" in capsys.readouterr().err


def test_merge_commit_is_refused(amend, git_repo, capsys) -> None:
    """A merge commit is not folded into either parent."""
    git_repo.commit_file("a.txt", "a\n", "base")
    git_repo.run_git("checkout", "-q", "-b", "side")
    git_repo.commit_file("side.txt", "side\n", "side")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.commit_file("main.txt", "main\n", "main")
    git_repo.run_git("merge", "--no-ff", "-m", "merge side", "side")
    old_head = git_repo.rev_parse()

    assert amend.main(["--yes"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "merge commit" in capsys.readouterr().err


def test_commit_outside_first_parent_is_refused(amend, git_repo, capsys) -> None:
    """A commit merged from a side branch is not on HEAD's first-parent history."""
    git_repo.commit_file("a.txt", "a\n", "base")
    git_repo.commit_file("main.txt", "main\n", "main")
    git_repo.run_git("checkout", "-q", "-b", "side")
    side = git_repo.commit_file("side.txt", "side\n", "side")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.run_git("merge", "--no-ff", "-m", "merge side", "side")
    git_repo.commit_file("after.txt", "after\n", "after merge")
    old_head = git_repo.rev_parse()

    assert amend.main([side, "--yes"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "first-parent" in capsys.readouterr().err


def test_dirty_worktree_is_refused(amend, git_repo, capsys) -> None:
    """Tracked changes must be committed or stashed first."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()
    git_repo.file("a.txt").write_text("dirty\n")

    assert amend.main(["--yes"]) == 1

    assert git_repo.rev_parse() == old_head
    assert git_repo.file("a.txt").read_text() == "dirty\n"
    assert "worktree" in capsys.readouterr().err


def test_staged_changes_are_amended_into_head(amend, git_repo) -> None:
    """A bare amend folds staged changes into HEAD and keeps its message."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    expected = metadata(git_repo, "HEAD")
    git_repo.file("b.txt").write_text("staged\n")
    git_repo.run_git("add", "b.txt")

    assert amend.main([]) == 0

    assert subjects(git_repo) == ["parent", "child"]
    assert git_repo.file("b.txt").read_text() == "staged\n"
    assert metadata(git_repo, "HEAD") == expected
    assert git_repo.output("status", "--short") == ""


def test_staged_amend_leaves_unstaged_changes_alone(amend, git_repo) -> None:
    """Only the index joins HEAD; a dirty file stays in the worktree."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    git_repo.file("b.txt").write_text("staged\n")
    git_repo.run_git("add", "b.txt")
    git_repo.file("b.txt").write_text("unstaged\n")

    assert amend.main([]) == 0

    assert git_repo.output("show", "HEAD:b.txt") == "staged"
    assert git_repo.file("b.txt").read_text() == "unstaged\n"
    assert git_repo.output("diff", "--cached", "--name-only") == ""
    assert git_repo.output("diff", "--name-only") == "b.txt"


def test_staged_changes_with_an_explicit_target_are_refused(
    amend, git_repo, capsys
) -> None:
    """The staged shortcut applies only to the default HEAD into HEAD^ amend."""
    parent = git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()
    git_repo.file("b.txt").write_text("staged\n")
    git_repo.run_git("add", "b.txt")

    assert amend.main([parent, "--yes"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "worktree" in capsys.readouterr().err


def test_untracked_files_do_not_block(amend, git_repo) -> None:
    """Untracked files survive the rewrite."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    git_repo.file("unrelated.txt").write_text("keep\n")

    assert amend.main(["--yes"]) == 0

    assert git_repo.file("unrelated.txt").read_text() == "keep\n"
    assert "?? unrelated.txt" in git_repo.output("status", "--short")


def test_dry_run_prints_plan_and_changes_nothing(amend, git_repo, capsys) -> None:
    """--dry-run shows the amend direction without rewriting history."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()

    assert amend.main(["--dry-run"]) == 0

    output = capsys.readouterr().out
    assert "Amend" in output
    assert "into " in output
    assert " parent" in output
    assert git_repo.rev_parse() == old_head
    assert backup_refs(git_repo) == []


def test_dry_run_is_allowed_on_a_dirty_worktree(amend, git_repo) -> None:
    """Planning does not touch the worktree, so a dry run may be dirty."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    git_repo.file("a.txt").write_text("dirty\n")

    assert amend.main(["--dry-run"]) == 0


def test_amend_undo_restores_the_pre_amend_history(amend, git_repo) -> None:
    """git amend-undo recognizes the rewrite and restores the old commits."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()

    assert amend.main(["--yes"]) == 0

    result = subprocess.run(
        [str(ROOT / "git-amend-undo")],
        cwd=git_repo.path,
        env=git_repo.env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert git_repo.rev_parse() == old_head
    assert git_repo.output("status", "--short") == ""


def test_backup_points_at_the_old_head(amend, git_repo) -> None:
    """The backup branch restores the pre-amend tip."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()

    assert amend.main(["--yes"]) == 0

    refs = backup_refs(git_repo)
    assert len(refs) == 1
    assert refs[0].startswith("backup/amend-")
    assert git_repo.rev_parse(refs[0]) == old_head


def test_no_backup_skips_the_backup_branch(amend, git_repo, capsys) -> None:
    """--no-backup leaves no backup ref behind."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")

    assert amend.main(["--no-backup", "--yes"]) == 0

    assert backup_refs(git_repo) == []
    assert "none (--no-backup)" in capsys.readouterr().out


def test_single_elided_commit_skips_confirmation(
    amend, git_repo, monkeypatch, capsys
) -> None:
    """Folding one commit needs no prompt, even without a terminal."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    old_head = git_repo.rev_parse()
    monkeypatch.setattr(sys, "stdin", io.StringIO())

    assert amend.main([]) == 0

    assert git_repo.rev_parse() != old_head
    out = capsys.readouterr().out
    assert "Created" in out
    assert "Undo: git reset --soft" in out


def test_declining_confirmation_exits_zero(
    amend, git_repo, monkeypatch, capsys
) -> None:
    """Answering no leaves history alone and exits successfully."""
    git_repo.commit_file("a.txt", "a\n", "base")
    git_repo.commit_file("b.txt", "b\n", "parent")
    git_repo.commit_file("c.txt", "c\n", "child")
    old_head = git_repo.rev_parse()
    monkeypatch.setattr(sys, "stdin", _Terminal("n\n"))

    assert amend.main(["HEAD^^"]) == 0

    assert git_repo.rev_parse() == old_head
    assert "Aborted" in capsys.readouterr().out


def test_confirmation_is_required_without_a_terminal(
    amend, git_repo, monkeypatch, capsys
) -> None:
    """A non-interactive stdin cannot silently rewrite a multi-commit range."""
    git_repo.commit_file("a.txt", "a\n", "base")
    git_repo.commit_file("b.txt", "b\n", "parent")
    git_repo.commit_file("c.txt", "c\n", "child")
    old_head = git_repo.rev_parse()
    monkeypatch.setattr(sys, "stdin", io.StringIO())

    assert amend.main(["HEAD^^"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "terminal" in capsys.readouterr().err


def test_git_dispatches_amend_to_the_script(git_repo) -> None:
    """git amend runs the git-amend executable found on PATH."""
    git_repo.commit_file("a.txt", "a\n", "parent")
    git_repo.commit_file("b.txt", "b\n", "child")
    env = git_repo.env
    env["PATH"] = os.pathsep.join([str(ROOT), env.get("PATH", "")])

    result = subprocess.run(
        ["git", "amend", "--dry-run"],
        cwd=git_repo.path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Amend" in result.stdout
