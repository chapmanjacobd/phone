#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for git-drop."""

from __future__ import annotations

import pytest


@pytest.fixture
def drop(load_script):
    """Load git-drop once for a test."""
    return load_script("git-drop", "git_drop")


def subjects(repo) -> list[str]:
    """Return the commit subjects on HEAD, oldest first."""
    return repo.output("log", "--reverse", "--format=%s").splitlines()


def linear_history(repo) -> tuple[str, str, str]:
    """Create base, target, and later commits, each adding one file."""
    base = repo.commit_file("base.txt", "base\n", "base")
    target = repo.commit_file("target.txt", "target\n", "target")
    later = repo.commit_file("later.txt", "later\n", "later")
    return base, target, later


def test_drops_a_commit_and_replays_later_commits(drop, git_repo, capsys) -> None:
    """Only the named commit disappears; later commits land on its parent."""
    base, target, later = linear_history(git_repo)

    assert drop.main([target]) == 0

    assert subjects(git_repo) == ["base", "later"]
    assert git_repo.output("rev-list", "--count", "HEAD") == "2"
    assert git_repo.rev_parse("HEAD^") == base
    assert not git_repo.file("target.txt").exists()
    assert git_repo.file("later.txt").exists()
    assert git_repo.output("diff", "--name-status", later, "HEAD") == "D\ttarget.txt"
    assert git_repo.output("status", "--short") == ""
    assert f"Undo: git reset --hard {later}" in capsys.readouterr().out


def test_drops_head(drop, git_repo) -> None:
    """Dropping HEAD moves the branch back to its parent."""
    base = git_repo.commit_file("base.txt", "base\n", "base")
    git_repo.commit_file("target.txt", "target\n", "target")

    assert drop.main(["HEAD"]) == 0

    assert git_repo.rev_parse() == base
    assert subjects(git_repo) == ["base"]
    assert not git_repo.file("target.txt").exists()
    assert git_repo.output("status", "--short") == ""


def test_drops_several_commits_newest_first(drop, git_repo) -> None:
    """Several targets are dropped even when named oldest first."""
    base = git_repo.commit_file("base.txt", "base\n", "base")
    first = git_repo.commit_file("first.txt", "first\n", "first")
    git_repo.commit_file("second.txt", "second\n", "second")
    third = git_repo.commit_file("third.txt", "third\n", "third")
    git_repo.commit_file("fourth.txt", "fourth\n", "fourth")

    assert drop.main([first, third]) == 0

    assert subjects(git_repo) == ["base", "second", "fourth"]
    assert git_repo.rev_parse("HEAD^^") == base
    assert git_repo.output("show", "-s", "--format=%s", "HEAD^") == "second"
    assert git_repo.output("show", "-s", "--format=%s", "HEAD") == "fourth"
    assert not git_repo.file("first.txt").exists()
    assert not git_repo.file("third.txt").exists()
    assert git_repo.file("second.txt").exists()
    assert git_repo.file("fourth.txt").exists()


def test_drops_adjacent_commits(drop, git_repo) -> None:
    """Adjacent targets are both removed from one branch."""
    base = git_repo.commit_file("base.txt", "base\n", "base")
    first = git_repo.commit_file("first.txt", "first\n", "first")
    second = git_repo.commit_file("second.txt", "second\n", "second")

    assert drop.main([first, second]) == 0

    assert subjects(git_repo) == ["base"]
    assert git_repo.rev_parse() == base
    assert not git_repo.file("first.txt").exists()
    assert not git_repo.file("second.txt").exists()


def test_later_changes_apply_on_top_of_the_dropped_commit(drop, git_repo) -> None:
    """A later patch is replayed instead of its recorded tree being reused."""
    original = "one\ntwo\nthree\nfour\nfive\nsix\nseven\n"
    dropped = "one\nTARGET\nthree\nfour\nfive\nsix\nseven\n"
    replayed = "one\nTARGET\nthree\nfour\nfive\nLATER\nseven\n"
    expected = "one\ntwo\nthree\nfour\nfive\nLATER\nseven\n"
    git_repo.commit_file("f.txt", original, "base")
    git_repo.file("f.txt").write_text(dropped)
    git_repo.run_git("commit", "-am", "target")
    target = git_repo.rev_parse()
    git_repo.file("f.txt").write_text(replayed)
    git_repo.run_git("commit", "-am", "later")

    assert drop.main([target]) == 0

    assert git_repo.file("f.txt").read_text() == expected
    assert subjects(git_repo) == ["base", "later"]


def test_merges_above_the_dropped_commit_are_preserved(drop, git_repo) -> None:
    """Dropping below a merge keeps the merge and both of its lines."""
    git_repo.commit_file("base.txt", "base\n", "base")
    target = git_repo.commit_file("target.txt", "target\n", "target")
    git_repo.run_git("checkout", "-q", "-b", "side")
    git_repo.commit_file("side.txt", "side\n", "side")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.commit_file("main.txt", "main\n", "main")
    git_repo.run_git("merge", "--no-ff", "-m", "merge side", "side")
    old_head = git_repo.rev_parse()

    assert drop.main([target]) == 0

    assert git_repo.output("rev-list", "--count", "--min-parents=2", "HEAD") == "1"
    assert len(git_repo.output("rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    assert not git_repo.file("target.txt").exists()
    assert git_repo.file("side.txt").exists()
    assert git_repo.file("main.txt").exists()
    assert git_repo.output("diff", "--name-status", old_head, "HEAD") == "D\ttarget.txt"


def test_dry_run_prints_plan_and_changes_nothing(drop, git_repo, capsys) -> None:
    """--dry-run shows the target and undo commit without rewriting history."""
    _, target, later = linear_history(git_repo)

    assert drop.main([target, "--dry-run"]) == 0

    assert git_repo.rev_parse() == later
    assert subjects(git_repo) == ["base", "target", "later"]
    assert not git_repo.has_rebase_state()
    out = capsys.readouterr().out
    assert "Drop " in out
    assert "target" in out
    assert f"Undo: git reset --hard {later}" in out
    assert "Dry run" in out


def test_reflog_names_each_dropped_commit(drop, git_repo) -> None:
    """The branch reflog records dropped commits by hash and subject."""
    git_repo.commit_file("base.txt", "base\n", "base")
    first = git_repo.commit_file("first.txt", "first\n", "first")
    git_repo.commit_file("middle.txt", "middle\n", "middle")
    second = git_repo.commit_file("second.txt", "second\n", "second")

    assert drop.main([first, second]) == 0

    messages = git_repo.output("reflog", "--format=%gs").splitlines()
    assert any(line.startswith(f"drop {first[:7]} first") for line in messages)
    assert any(line.startswith(f"drop {second[:7]} second") for line in messages)


def test_root_commit_is_refused(drop, git_repo, capsys) -> None:
    """A root commit has no parent to replay later commits onto."""
    git_repo.commit_file("base.txt", "base\n", "base")
    old_head = git_repo.rev_parse()

    assert drop.main(["HEAD"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "root commit" in capsys.readouterr().err


def test_merge_commit_is_refused(drop, git_repo, capsys) -> None:
    """Dropping a merge commit itself is not supported."""
    git_repo.commit_file("base.txt", "base\n", "base")
    git_repo.run_git("checkout", "-q", "-b", "side")
    git_repo.commit_file("side.txt", "side\n", "side")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.commit_file("main.txt", "main\n", "main")
    git_repo.run_git("merge", "--no-ff", "-m", "merge side", "side")
    old_head = git_repo.rev_parse()

    assert drop.main(["HEAD"]) == 1

    assert git_repo.rev_parse() == old_head
    assert "merge commit" in capsys.readouterr().err


def test_side_branch_commit_is_refused(drop, git_repo, capsys) -> None:
    """A commit merged from a side branch is not on the first-parent history."""
    git_repo.commit_file("base.txt", "base\n", "base")
    git_repo.commit_file("main.txt", "main\n", "main")
    git_repo.run_git("checkout", "-q", "-b", "side")
    side = git_repo.commit_file("side.txt", "side\n", "side")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.run_git("merge", "--no-ff", "-m", "merge side", "side")
    old_head = git_repo.rev_parse()

    assert drop.main([side]) == 1

    assert git_repo.rev_parse() == old_head
    assert "first-parent" in capsys.readouterr().err


def test_commit_outside_head_history_is_refused(drop, git_repo, capsys) -> None:
    """A commit on another branch cannot be dropped from HEAD."""
    git_repo.commit_file("base.txt", "base\n", "base")
    git_repo.run_git("checkout", "-q", "-b", "other")
    other = git_repo.commit_file("other.txt", "other\n", "other")
    git_repo.run_git("checkout", "-q", "main")
    git_repo.commit_file("main.txt", "main\n", "main")
    old_head = git_repo.rev_parse()

    assert drop.main([other]) == 1

    assert git_repo.rev_parse() == old_head
    assert "ancestor" in capsys.readouterr().err


def test_dirty_worktree_is_refused(drop, git_repo, capsys) -> None:
    """Tracked changes must be committed or stashed first."""
    _, target, later = linear_history(git_repo)
    git_repo.file("base.txt").write_text("dirty\n")

    assert drop.main([target]) == 1

    assert git_repo.rev_parse() == later
    assert git_repo.file("base.txt").read_text() == "dirty\n"
    assert "worktree" in capsys.readouterr().err


def test_staged_changes_are_refused(drop, git_repo, capsys) -> None:
    """A staged change must be committed or stashed first."""
    _, target, later = linear_history(git_repo)
    git_repo.file("base.txt").write_text("staged\n")
    git_repo.run_git("add", "base.txt")

    assert drop.main([target]) == 1

    assert git_repo.rev_parse() == later
    assert git_repo.output("diff", "--cached", "--name-only") == "base.txt"
    assert "worktree" in capsys.readouterr().err


def test_unfinished_operation_is_refused(drop, git_repo, capsys) -> None:
    """A rebase in progress must be finished before another rewrite."""
    _, target, later = linear_history(git_repo)
    (git_repo.git_dir() / "rebase-merge").mkdir()

    assert drop.main([target]) == 1

    assert git_repo.rev_parse() == later
    assert "rebase-merge is in progress" in capsys.readouterr().err


def test_unknown_revision_is_refused(drop, git_repo, capsys) -> None:
    """A revision that does not name a commit is reported."""
    linear_history(git_repo)

    assert drop.main(["nope"]) == 1

    assert "not a commit: nope" in capsys.readouterr().err


def test_conflict_stops_and_leaves_the_rebase_to_finish(drop, git_repo, capsys) -> None:
    """A conflicting replay stops with the rebase in place and instructions."""
    git_repo.commit_file("f.txt", "one\ntwo\nthree\n", "base")
    git_repo.file("f.txt").write_text("one\nTARGET\nthree\n")
    git_repo.run_git("commit", "-am", "target")
    target = git_repo.rev_parse()
    git_repo.file("f.txt").write_text("one\nLATER\nfour\n")
    git_repo.run_git("commit", "-am", "later")

    assert drop.main([target]) == 1

    err = capsys.readouterr().err
    assert "git rebase --continue" in err
    assert "git abort" in err
    assert git_repo.has_rebase_state()
    git_repo.run_git("rebase", "--abort")
    assert subjects(git_repo) == ["base", "target", "later"]
