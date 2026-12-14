#!/usr/bin/env python3
"""reader -- read text files in a pager without losing your place.

The queue is a root directory's text files in a stable (natural) sort order;
progress is a plain-text list of relative paths under

    $XDG_STATE_HOME/reader/<root-name>-<hash>/
        root    absolute root path
        seen    one relative path per line, in the order you finished them
        cursor  the file currently open (survives ^C, crashes, closed terms)

Pager exit codes drive the state machine:

    0   q      -> mark seen, open the next file
    2   ^C     -> stop here and keep the cursor on this file
    else       -> stop without marking, so the file stays pending

`less -K` (the default pager) is what makes ^C exit with status 2 instead of
returning to the less prompt, so plain `less` works the way you would hope.

Resuming starts at the cursor, then wraps to the top of the queue, so a file
inserted before your saved position is drained in the same run. Each root gets
its own state directory, so passing several roots keeps their progress apart.
With --overlap the pager reads the tail and the file from stdin, so less shows
"Standard input" instead of a filename for those pages.
"""

from __future__ import annotations

import argparse
import fcntl
import fnmatch
import hashlib
import logging
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

VERSION = "1.0"

DEFAULT_PAGER = "less -K -R -S"
BINARY_PROBE = 8192
DEFAULT_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "node_modules",
}

log = logging.getLogger("reader")


def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key where ch2 comes before ch10, and digits compare numerically."""
    parts = re.split(r"(\d+)", text)
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold()) for part in parts
    )


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")
    return cleaned or "root"


@dataclass(frozen=True)
class Paths:
    """Filesystem locations for one root's progress."""

    dir: Path
    root_file: Path
    seen: Path
    cursor: Path
    lock: Path

    @classmethod
    def for_root(cls, root: Path, state_home: Path | None = None) -> Paths:
        root = root.resolve()
        base = state_home or Path(
            os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")
        )
        digest = hashlib.sha256(str(root).encode()).hexdigest()[:12]
        directory = Path(base) / "reader" / f"{_slug(root.name)}-{digest}"
        return cls(
            dir=directory,
            root_file=directory / "root",
            seen=directory / "seen",
            cursor=directory / "cursor",
            lock=directory / "lock",
        )


@contextmanager
def _locked(path: Path) -> Generator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _write_lines(path: Path, lines: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    tmp.write_text("".join(f"{line}\n" for line in lines))
    os.replace(tmp, path)


@dataclass
class State:
    paths: Paths
    root: Path
    seen: list[str]
    cursor: str | None = None

    @classmethod
    def load(cls, paths: Paths, root: Path) -> State:
        seen: list[str] = []
        cursor: str | None = None
        try:
            seen = [line for line in paths.seen.read_text().splitlines() if line]
        except FileNotFoundError:
            pass
        try:
            value = paths.cursor.read_text().strip()
            cursor = value or None
        except FileNotFoundError:
            pass
        return cls(paths=paths, root=root, seen=seen, cursor=cursor)

    def save_seen(self) -> None:
        with _locked(self.paths.lock):
            _write_lines(self.paths.root_file, [str(self.root)])
            _write_lines(self.paths.seen, self.seen)

    def set_cursor(self, rel: str) -> None:
        self.cursor = rel
        with _locked(self.paths.lock):
            _write_lines(self.paths.root_file, [str(self.root)])
            _write_lines(self.paths.cursor, [rel])

    def mark_seen(self, rel: str) -> None:
        self.cursor = None
        if rel not in self.seen:
            self.seen.append(rel)
        with _locked(self.paths.lock):
            _write_lines(self.paths.root_file, [str(self.root)])
            _write_lines(self.paths.seen, self.seen)
            _write_lines(self.paths.cursor, [])

    def prune(self, root: Path) -> None:
        """Drop entries whose files vanished, but only while the root is readable."""
        kept = [rel for rel in self.seen if _target_path(root, rel).exists()]
        missing = len(self.seen) - len(kept)
        self.seen = kept
        if self.cursor and not _target_path(root, self.cursor).exists():
            self.cursor = None
            with _locked(self.paths.lock):
                _write_lines(self.paths.cursor, [])
        if missing:
            log.info("pruned %d missing path(s) from seen", missing)
            self.save_seen()

    def forget(self, patterns: Sequence[str]) -> int:
        before = len(self.seen)
        self.seen = [
            rel for rel in self.seen if not any(_matches(rel, pat) for pat in patterns)
        ]
        if self.cursor and any(_matches(self.cursor, pat) for pat in patterns):
            self.cursor = None
            with _locked(self.paths.lock):
                _write_lines(self.paths.cursor, [])
        forgotten = before - len(self.seen)
        if forgotten:
            self.save_seen()
        return forgotten

    def rewind(self, count: int) -> int:
        dropped = min(count, len(self.seen))
        del self.seen[len(self.seen) - dropped :]
        self.cursor = None
        with _locked(self.paths.lock):
            _write_lines(self.paths.seen, self.seen)
            _write_lines(self.paths.cursor, [])
        return dropped

    def reset(self) -> None:
        self.seen = []
        self.cursor = None
        with _locked(self.paths.lock):
            _write_lines(self.paths.seen, [])
            _write_lines(self.paths.cursor, [])


def _matches(rel: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(rel, pattern):
        return True
    # A bare glob like "*.md" should also match files in subdirectories.
    return "/" not in pattern and fnmatch.fnmatchcase(Path(rel).name, pattern)


def _nonnegative_int(value: str, label: str = "value") -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{label} must be an integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError(f"{label} must be non-negative")
    return parsed


@dataclass(frozen=True)
class QueueOptions:
    includes: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    sort: str = "path"
    reverse: bool = False
    default_skips: bool = True
    depth: int | None = None


def _selected(rel: str, options: QueueOptions) -> bool:
    if options.includes and not any(_matches(rel, pat) for pat in options.includes):
        return False
    return not any(_matches(rel, pat) for pat in options.excludes)


def _is_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return b"\0" in handle.read(BINARY_PROBE)
    except OSError:
        return True


def build_queue(root: Path, options: QueueOptions) -> list[str]:
    queue: list[str] = []
    stats: dict[str, os.stat_result] = {}
    if root.is_file():
        rel = root.name
        if not _selected(rel, options):
            return queue
        try:
            info = root.stat()
        except OSError:
            log.debug("skipping unreadable %s", rel)
            return queue
        if _is_binary(root):
            log.debug("skipping %s", rel)
            return queue
        queue.append(rel)
        stats[rel] = info
    elif not root.is_dir():
        return queue

    for dirpath, dirnames, filenames in os.walk(root):
        if options.default_skips:
            dirnames[:] = [name for name in dirnames if name not in DEFAULT_SKIP_DIRS]
        relative_dir = Path(dirpath).relative_to(root)
        current_depth = len(relative_dir.parts)
        if options.depth is not None and current_depth >= options.depth:
            dirnames[:] = []
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            if not _selected(rel, options):
                continue
            try:
                info = full.stat()
            except OSError:
                log.debug("skipping unreadable %s", rel)
                continue
            if not full.is_file() or _is_binary(full):
                log.debug("skipping %s", rel)
                continue
            queue.append(rel)
            stats[rel] = info

    if options.sort == "path":
        key = natural_key
    elif options.sort == "mtime":
        key = lambda rel: (stats[rel].st_mtime, natural_key(rel))
    else:
        key = lambda rel: (stats[rel].st_size, natural_key(rel))
    queue.sort(key=key, reverse=options.reverse)
    return queue


def choose_start(
    queue: Sequence[str], seen: Sequence[str], cursor: str | None
) -> str | None:
    seen_set = set(seen)
    if cursor and cursor in queue and cursor not in seen_set:
        return cursor
    for rel in queue:
        if rel not in seen_set:
            return rel
    return None


def _overlap_lines(root: Path, seen: Sequence[str], rel: str, count: int) -> list[str]:
    if count <= 0:
        return []
    previous = next(
        (candidate for candidate in reversed(seen) if candidate != rel), None
    )
    if previous is None:
        return []
    try:
        with open(_target_path(root, previous), "r", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return lines[-count:]


def _run_pager(pager: list[str], target: Path, overlap: Sequence[str]) -> int:
    if not overlap:
        try:
            return subprocess.call([*pager, str(target)])
        except FileNotFoundError:
            print(f"reader: pager not found: {pager[0]}", file=sys.stderr)
            return 127
        except OSError as exc:
            print(f"reader: cannot run pager {pager[0]}: {exc}", file=sys.stderr)
            return 126

    try:
        process = subprocess.Popen(pager, stdin=subprocess.PIPE, text=True)
    except FileNotFoundError:
        print(f"reader: pager not found: {pager[0]}", file=sys.stderr)
        return 127
    assert process.stdin is not None
    try:
        process.stdin.writelines(overlap)
        with open(target, "r", errors="replace") as handle:
            while chunk := handle.read(65536):
                process.stdin.write(chunk)
        process.stdin.close()
    except BrokenPipeError:
        pass
    return process.wait()


def pager_command(args: argparse.Namespace) -> list[str]:
    command = (
        args.pager
        or os.environ.get("READER_PAGER")
        or os.environ.get("PAGER")
        or DEFAULT_PAGER
    )
    pager = shlex.split(command)
    # Without -K, less ignores ^C and shows a prompt instead of exiting, which
    # would break the resume-on-interrupt contract.
    if (
        pager
        and Path(pager[0]).name == "less"
        and not any(flag in pager for flag in ("-K", "--quit-on-intr"))
    ):
        pager.insert(1, "-K")
    return pager


def _queue_options(args: argparse.Namespace) -> QueueOptions:
    return QueueOptions(
        includes=tuple(args.include or ()),
        excludes=tuple(args.exclude or ()),
        sort=args.sort,
        reverse=args.reverse,
        default_skips=not args.no_default_skips,
        depth=args.depth,
    )


def _has_custom_prompt(pager: Sequence[str]) -> bool:
    return any(arg == "-P" or arg.startswith(("-P", "--prompt")) for arg in pager)


def _prompt_text(text: str) -> str:
    """Escape text for a less prompt: % expands, and .?: start/end conditions."""
    text = text.replace("\\", "\\\\").replace("%", "%%")
    return re.sub(r"([.?:])", r"\\\1", text)


def pager_for_file(
    pager: Sequence[str], rel: str, position: int, total: int, percent: bool = True
) -> list[str]:
    """Add a per-file long prompt showing the queue position and read percent.

    One less process per file means less's own %i/%m would always be 1/1, so the
    position is baked into the prompt; only the percentage stays dynamic.
    """
    if Path(pager[0]).name != "less" or _has_custom_prompt(pager):
        return list(pager)
    label = f"[{position}/{total}] {_prompt_text(rel)}"
    if percent:
        label += " — %pB%%"
    return [*pager, "-M", f"--prompt=M{label}"]


def _target_path(root: Path, rel: str) -> Path:
    return root if root.is_file() else root / rel


def _read_root(
    root: Path, args: argparse.Namespace, start_override: str | None = None
) -> tuple[int, bool]:
    if not root.is_dir() and not root.is_file():
        print(f"reader: not a file or directory: {root}", file=sys.stderr)
        return 2, False

    paths = Paths.for_root(root, args.state_dir)
    state = State.load(paths, root)
    state.prune(root)
    queue = build_queue(root, _queue_options(args))

    if not queue:
        print(f"reader: no matching text files in {root}", file=sys.stderr)
        return 1, False

    start = (
        start_override
        if start_override in queue
        else choose_start(queue, state.seen, state.cursor)
    )
    if start is None:
        log.info("everything in %s has been read", root)
        return 1, False
    start_index = queue.index(start)

    if args.print:
        print(str(_target_path(root, start).resolve()))
        return 0, False

    pager = pager_command(args)
    if not pager:
        print("reader: empty pager command", file=sys.stderr)
        return 2, False

    # Resume at the cursor, then wrap so files inserted earlier in the sort
    # order are drained in this run instead of waiting for the next one.
    order = list(range(start_index, len(queue))) + list(range(start_index))
    seen_set = set(state.seen)
    pending = sum(1 for rel in queue if rel not in seen_set)
    if start in seen_set:
        pending += 1  # --last re-reads a finished file

    read_any = False
    opened = 0
    opened_start = False
    for index in order:
        rel = queue[index]
        is_start = rel == start and not opened_start
        if rel in state.seen and not is_start:
            continue
        opened_start = True
        target = _target_path(root, rel)
        if not os.access(target, os.R_OK):
            print(f"reader: cannot read {rel}; leaving it pending", file=sys.stderr)
            continue

        opened += 1
        state.set_cursor(rel)
        print(f"reader: [{opened}/{pending}] {rel}", file=sys.stderr)
        overlap = _overlap_lines(root, state.seen, rel, args.overlap)
        command = pager_for_file(pager, rel, opened, pending, percent=not overlap)
        code = _run_pager(command, target, overlap)

        if code == 0:
            state.mark_seen(rel)
            read_any = True
        elif code == 2:
            print(f"reader: stopped at {rel}", file=sys.stderr)
            return 130, read_any
        else:
            print(f"reader: pager exited {code}; {rel} stays pending", file=sys.stderr)
            return 1, read_any

    return 0, read_any


def _list_root(root: Path, args: argparse.Namespace) -> int:
    if not root.is_dir() and not root.is_file():
        print(f"reader: not a file or directory: {root}", file=sys.stderr)
        return 2
    options = _queue_options(args)
    state = State.load(Paths.for_root(root, args.state_dir), root)
    queue = build_queue(root, options)
    seen = set(state.seen)
    start = choose_start(queue, state.seen, state.cursor)
    for rel in queue:
        mark = ">" if rel == start else ("✓" if rel in seen else " ")
        print(f"{mark} {rel}")
    return 0


def _mutate_root(root: Path, args: argparse.Namespace) -> int:
    state = State.load(Paths.for_root(root, args.state_dir), root)
    if args.reset:
        state.reset()
        print(f"reader: reset {root}", file=sys.stderr)
    elif args.forget:
        count = state.forget(args.forget)
        print(f"reader: forgot {count} file(s) in {root}", file=sys.stderr)
    elif args.rewind is not None:
        count = state.rewind(args.rewind)
        print(f"reader: rewound {count} file(s) in {root}", file=sys.stderr)
    return 0


def _last_target(root: Path, args: argparse.Namespace) -> str | None:
    state = State.load(Paths.for_root(root, args.state_dir), root)
    candidates = [rel for rel in (state.cursor, *reversed(state.seen)) if rel]
    return next((rel for rel in candidates if _target_path(root, rel).exists()), None)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reader",
        description="Read text files in a pager without losing your place.",
    )
    parser.add_argument(
        "roots",
        nargs="+",
        metavar="ROOT",
        help="file or directory (or files/directories) to read",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="base state directory (default: $XDG_STATE_HOME)",
    )
    parser.add_argument(
        "--pager", default=None, help=f"pager command (default: {DEFAULT_PAGER})"
    )
    parser.add_argument(
        "--sort",
        choices=("path", "mtime", "size"),
        default="path",
        help="queue order (default: path)",
    )
    parser.add_argument(
        "--reverse", action="store_true", help="reverse the queue order"
    )
    parser.add_argument(
        "--include",
        action="append",
        metavar="GLOB",
        help="only files matching GLOB (repeatable)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        metavar="GLOB",
        help="skip files matching GLOB (repeatable)",
    )
    parser.add_argument(
        "--no-default-skips",
        action="store_true",
        help="descend into .git, node_modules, etc.",
    )
    parser.add_argument(
        "--depth",
        type=lambda value: _nonnegative_int(value, "depth"),
        default=None,
        metavar="N",
        help="maximum directory depth below each root (0 = direct files only)",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        default=0,
        metavar="N",
        help="show the last N lines of the previous file",
    )
    parser.add_argument(
        "-l", "--list", action="store_true", help="show the queue and exit"
    )
    parser.add_argument(
        "--last", action="store_true", help="reopen the most recently read file"
    )
    parser.add_argument(
        "--print", action="store_true", help="print the next file's path and exit"
    )
    parser.add_argument(
        "--forget", nargs="+", metavar="GLOB", help="mark matching files unread"
    )
    parser.add_argument(
        "--rewind", type=int, metavar="N", help="mark the last N files unread"
    )
    parser.add_argument(
        "--reset", action="store_true", help="forget everything for these roots"
    )
    parser.add_argument(
        "-v", "--verbose", action="count", default=0, help="more logging (repeatable)"
    )
    parser.add_argument("--version", action="version", version=f"reader {VERSION}")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.WARNING
        if args.verbose == 0
        else (logging.INFO if args.verbose == 1 else logging.DEBUG),
        format="reader: %(message)s",
    )

    roots = [Path(root).expanduser().resolve() for root in args.roots]

    if args.reset or args.forget or args.rewind is not None:
        return max(_mutate_root(root, args) for root in roots)

    if args.list:
        return max(_list_root(root, args) for root in roots)

    starts: dict[Path, str | None] = {}
    if args.last:
        for root in roots:
            target = _last_target(root, args)
            if target is None:
                print(f"reader: no previous file in {root}", file=sys.stderr)
                return 1
            starts[root] = target

    status = 1
    for root in roots:
        code, read_any = _read_root(root, args, starts.get(root))
        if code == 130:
            return 130
        if code == 0 or (code == 1 and read_any):
            status = 0
        elif code == 2:
            status = 2
    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
