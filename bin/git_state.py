"""Shared SQLite state-file helpers for git-* commands.

Each command keeps its state in ``<git-dir>/<command>/state.sqlite``.  The
schema version is stored in SQLite's ``user_version`` pragma so a command can
reject state written by an incompatible version instead of misreading it.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

STATE_FILENAME = "state.sqlite"
SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")


class SqliteState:
    """A versioned SQLite state file."""

    def __init__(self, path: Path, schema: str, version: int = 1) -> None:
        self.path = Path(path)
        self.schema = schema
        self.version = version

    def _prepare(self, conn: sqlite3.Connection) -> None:
        current = conn.execute("PRAGMA user_version").fetchone()[0]
        if current == 0:
            conn.executescript(self.schema)
            conn.execute(f"PRAGMA user_version = {self.version}")
            conn.commit()
        elif current != self.version:
            raise sqlite3.DatabaseError(
                f"unsupported state schema version {current} (expected {self.version})"
            )

    @contextmanager
    def read(self) -> Generator[sqlite3.Connection | None, None, None]:
        """Yield a read connection, or None when the state file is absent."""
        if not self.path.exists():
            yield None
            return
        conn = sqlite3.connect(self.path, timeout=5.0)
        try:
            self._prepare(conn)
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Generator[sqlite3.Connection, None, None]:
        """Yield a connection whose transaction commits on success."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5.0)
        try:
            self._prepare(conn)
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def remove(self) -> None:
        """Delete the database and any journal or WAL sidecar files."""
        for suffix in ("", *SIDECAR_SUFFIXES):
            try:
                os.unlink(str(self.path) + suffix)
            except FileNotFoundError:
                pass
