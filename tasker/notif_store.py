#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Import Tasker notification spool lines into the SQLite FTS5 archive.

The spool lives on shared storage, so its contents are not trusted. Values are
passed to SQLite as bound parameters instead of being interpolated into SQL,
which keeps tabs, quotes, newlines, and SQL operators from changing the
statement. The importer also resumes an interrupted ``.importing`` file and
quarantines malformed lines rather than dropping them.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import sys
import time
from pathlib import Path

SCHEMA_VERSION = 2
MAX_TEXT = 65_536


def connect(db: Path) -> sqlite3.Connection:
    """Open the archive with a bounded wait for a concurrent writer."""
    connection = sqlite3.connect(db, timeout=5.0)
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def init_schema(connection: sqlite3.Connection) -> None:
    """Create or migrate the archive schema."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY,
            ts INTEGER NOT NULL,
            app TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS notifications_ts ON notifications(ts);
        CREATE VIRTUAL TABLE IF NOT EXISTS notifications_fts USING fts5(
            title, text, content='notifications', content_rowid='id'
        );
        CREATE TRIGGER IF NOT EXISTS notifications_ai AFTER INSERT ON notifications BEGIN
            INSERT INTO notifications_fts(rowid, title, text)
            VALUES (new.id, new.title, new.text);
        END;
        CREATE TRIGGER IF NOT EXISTS notifications_ad AFTER DELETE ON notifications BEGIN
            INSERT INTO notifications_fts(notifications_fts, rowid, title, text)
            VALUES ('delete', old.id, old.title, old.text);
        END;
        CREATE TRIGGER IF NOT EXISTS notifications_au AFTER UPDATE ON notifications BEGIN
            INSERT INTO notifications_fts(notifications_fts, rowid, title, text)
            VALUES ('delete', old.id, old.title, old.text);
            INSERT INTO notifications_fts(rowid, title, text)
            VALUES (new.id, new.title, new.text);
        END;
        """
    )
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(notifications)")
    }
    if "hash" not in columns:
        connection.execute("ALTER TABLE notifications ADD COLUMN hash TEXT")
        rows = connection.execute(
            "SELECT id, ts, app, title, text FROM notifications WHERE hash IS NULL"
        ).fetchall()
        for row in rows:
            connection.execute(
                "UPDATE notifications SET hash = ? WHERE id = ?",
                (_content_hash(*row[1:]), row[0]),
            )
    index_exists = connection.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type='index' AND name='notifications_hash'"
    ).fetchone()
    if index_exists is None:
        connection.execute(
            "DELETE FROM notifications WHERE hash IS NOT NULL AND id NOT IN "
            "(SELECT MIN(id) FROM notifications WHERE hash IS NOT NULL "
            "GROUP BY hash)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX notifications_hash "
            "ON notifications(hash)"
        )
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    connection.commit()


def _content_hash(ts: int, app: str, title: str, text: str) -> str:
    payload = "\0".join((str(ts), app, title, text))
    return hashlib.sha256(payload.encode("utf-8", "replace")).hexdigest()


def _timestamp(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        return int(time.time())
    if 1_000_000_000 <= number < 10_000_000_000:
        return number
    if 1_000_000_000_000 <= number < 10_000_000_000_000:
        return number // 1000
    return int(time.time())


def parse_line(line: str) -> tuple[int, str, str, str] | None:
    """Return one spool record, or None when the line is malformed."""
    fields = line.rstrip("\n").split("\t")
    if len(fields) < 4:
        return None
    text = "\t".join(fields[3:])[:MAX_TEXT]
    return (
        _timestamp(fields[0]),
        fields[1][:MAX_TEXT],
        fields[2][:MAX_TEXT],
        text,
    )


def quarantine(path: Path, line: str) -> None:
    """Keep an unparseable line for inspection instead of dropping it."""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line.rstrip("\n") + "\n")


def import_file(
    connection: sqlite3.Connection,
    source: Path,
    bad: Path,
) -> tuple[int, int]:
    """Import one spool file, returning (inserted, skipped) counts."""
    inserted = 0
    skipped = 0
    connection.execute("BEGIN IMMEDIATE")
    try:
        with source.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = parse_line(line)
                if record is None:
                    quarantine(bad, line)
                    print(
                        f"notif: skipped malformed spool line in {source}",
                        file=sys.stderr,
                    )
                    skipped += 1
                    continue
                ts, app, title, text = record
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO notifications"
                    "(ts, app, title, text, hash) VALUES (?, ?, ?, ?, ?)",
                    (ts, app, title, text, _content_hash(ts, app, title, text)),
                )
                if cursor.rowcount:
                    inserted += 1
                else:
                    skipped += 1
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return inserted, skipped


def restore_spool(spool: Path, importing: Path) -> None:
    """Put an uncommitted batch back at the front of the next spool run."""
    if not importing.exists():
        return
    with importing.open(encoding="utf-8", errors="replace") as source:
        payload = source.read()
    with spool.open("a", encoding="utf-8") as destination:
        destination.write(payload)


def import_spool(db: Path, spool: Path) -> int:
    """Import an interrupted batch and the current spool."""
    db.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(db)
    try:
        init_schema(connection)
        imported = 0
        skipped = 0
        importing = spool.with_name(spool.name + ".importing")
        bad = spool.with_name(spool.name + ".bad")

        if importing.exists():
            try:
                count, dropped = import_file(connection, importing, bad)
            except sqlite3.Error:
                restore_spool(spool, importing)
                raise
            imported += count
            skipped += dropped
            importing.unlink()

        if not spool.exists():
            if imported:
                print(f"imported {imported} notification(s)")
                return 0
            print("no notifications to import")
            return 0

        os.replace(spool, importing)
        try:
            count, dropped = import_file(connection, importing, bad)
        except sqlite3.Error:
            restore_spool(spool, importing)
            raise
        imported += count
        skipped += dropped
        importing.unlink(missing_ok=True)
        if imported:
            print(f"imported {imported} notification(s)")
        else:
            print("no notifications to import")
        if skipped:
            print(
                f"notif: skipped {skipped} duplicate or malformed line(s)",
                file=sys.stderr,
            )
        return 0
    finally:
        connection.close()


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    importer = subparsers.add_parser("import", help="import a notification spool")
    importer.add_argument("--db", type=Path, required=True)
    importer.add_argument("--spool", type=Path, required=True)

    init = subparsers.add_parser("init", help="create or migrate the archive")
    init.add_argument("--db", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "import":
            return import_spool(args.db, args.spool)
        args.db.parent.mkdir(parents=True, exist_ok=True)
        connection = connect(args.db)
        try:
            init_schema(connection)
        finally:
            connection.close()
        return 0
    except (OSError, sqlite3.Error) as error:
        print(f"notif: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
