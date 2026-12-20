#!/usr/bin/env pytest
"""Tests for the shared SQLite state helper."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import git_state


def test_read_missing_state_returns_no_connection(tmp_path: Path) -> None:
    """A missing state file reads as absent without creating anything."""
    state = git_state.SqliteState(tmp_path / "state.sqlite", "CREATE TABLE t (v TEXT)")

    with state.read() as conn:
        assert conn is None
    assert not state.path.exists()


def test_write_creates_schema_and_persists_rows(tmp_path: Path) -> None:
    """Writing initializes the schema once and later reads see the rows."""
    state = git_state.SqliteState(
        tmp_path / "nested" / "state.sqlite",
        "CREATE TABLE items (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
        version=3,
    )

    with state.write() as conn:
        conn.execute("INSERT INTO items VALUES (?, ?)", ("a", "1"))

    with state.read() as conn:
        assert conn is not None
        assert conn.execute("SELECT name, value FROM items").fetchall() == [("a", "1")]
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3


def test_write_rolls_back_on_error(tmp_path: Path) -> None:
    """A failed write transaction does not leave a partial update behind."""
    state = git_state.SqliteState(
        tmp_path / "state.sqlite",
        "CREATE TABLE items (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
    )
    with state.write() as conn:
        conn.execute("INSERT INTO items VALUES (?, ?)", ("a", "1"))

    with pytest.raises(RuntimeError), state.write() as conn:
        conn.execute("UPDATE items SET value = ? WHERE name = ?", ("2", "a"))
        raise RuntimeError("boom")

    with state.read() as conn:
        assert conn is not None
        assert conn.execute("SELECT value FROM items WHERE name = 'a'").fetchone() == (
            "1",
        )


def test_wrong_schema_version_is_rejected(tmp_path: Path) -> None:
    """An unexpected schema version fails loudly instead of misreading data."""
    path = tmp_path / "state.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 2")
    state = git_state.SqliteState(path, "CREATE TABLE t (v TEXT)", version=1)

    with pytest.raises(sqlite3.DatabaseError), state.read() as conn:
        pass


def test_remove_deletes_database_and_journal_files(tmp_path: Path) -> None:
    """Removing state clears the database and any sidecar files."""
    state = git_state.SqliteState(tmp_path / "state.sqlite", "CREATE TABLE t (v TEXT)")
    with state.write() as conn:
        conn.execute("INSERT INTO t VALUES ('x')")
    Path(str(state.path) + "-journal").write_text("stale")
    Path(str(state.path) + "-wal").write_text("stale")

    state.remove()

    assert not state.path.exists()
    assert not Path(str(state.path) + "-journal").exists()
    assert not Path(str(state.path) + "-wal").exists()
    state.remove()
