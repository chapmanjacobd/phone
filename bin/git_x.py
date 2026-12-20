"""Shared helpers for the git-x* cross-repository commands."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field


class GxError(Exception):
    """A fatal usage or target-resolution error (exit status 2)."""

    def __init__(self, name: str, message: str) -> None:
        super().__init__(f"{name}: {message}")
        self.name = name
        self.message = message


@dataclass(frozen=True)
class Entry:
    """One tree entry."""

    mode: str
    oid: str


@dataclass(frozen=True)
class Target:
    """A parsed REPO[@REF][:PATH] target."""

    raw: str
    repo: str
    ref: str
    path: str
    treeish: str


@dataclass
class Loaded:
    """A parsed target and its recursively listed tree entries."""

    target: Target
    entries: dict[str, Entry] = field(default_factory=dict)


@dataclass
class Comparison:
    """The path-by-path result of comparing two targets."""

    a: Loaded
    b: Loaded
    only_a: list[str]
    only_b: list[str]
    modified: list[str]
    mode_only: list[str]
    same_paths: list[str]
    move_from: list[str]
    move_to: list[str]

    @property
    def same(self) -> int:
        return len(self.same_paths)


def run_git(
    args: Sequence[str],
    repo: str | None = None,
    *,
    input: bytes | None = None,
    cwd: str | None = None,
    capture: bool = True,
    stdout: int | None = None,
    stderr: int | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run git and return the completed process."""
    command = ["git"]
    if repo is not None:
        command += ["-C", repo]
    command += list(args)
    if capture:
        return subprocess.run(
            command,
            input=input,
            cwd=cwd,
            capture_output=True,
            check=False,
        )
    return subprocess.run(
        command,
        input=input,
        cwd=cwd,
        stdout=stdout,
        stderr=stderr,
        check=False,
    )


def sort_paths(paths: Sequence[str]) -> list[str]:
    """Sort paths with C (bytewise) ordering."""
    return sorted(paths, key=os.fsencode)


def glob_matches(path: str, globs: Sequence[str]) -> bool:
    """Return whether *path* matches any shell glob in *globs*."""
    if not globs:
        return True
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in globs)


class GitX:
    """Operations shared by the git-x* scripts."""

    def __init__(self, name: str) -> None:
        self.name = name

    def die(self, message: str) -> None:
        """Raise a fatal error prefixed with this command's name."""
        raise GxError(self.name, message)

    def git(
        self,
        args: Sequence[str],
        repo: str | None = None,
        *,
        input: bytes | None = None,
        cwd: str | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """Run git with captured output."""
        return run_git(args, repo=repo, input=input, cwd=cwd)

    def parse_target(self, target: str, allow_file: bool = False) -> Target:
        """Parse and validate REPO[@REF][:PATH]."""
        if not target:
            self.die("empty target")

        rest = target
        path = ""
        colon = target.find(":")
        if colon != -1:
            rest = target[:colon]
            path = target[colon + 1 :]

        if rest == "~":
            rest = os.environ.get("HOME", "")
        elif rest.startswith("~/"):
            rest = os.environ.get("HOME", "") + "/" + rest[2:]

        if os.path.isdir(rest):
            repo = rest
            ref = "HEAD"
        elif "@" in rest:
            repo, ref = rest.rsplit("@", 1)
        else:
            repo = rest
            ref = "HEAD"

        if not repo:
            repo = "."
        if not ref:
            ref = "HEAD"

        path = path.removeprefix("./")
        while path.endswith("/"):
            path = path[:-1]

        result = self.git(["rev-parse", "--git-dir"], repo=repo)
        if result.returncode != 0:
            self.die(f"not a git repository: {repo}")

        result = self.git(
            ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{tree}}"],
            repo=repo,
        )
        if result.returncode != 0:
            self.die(f"no such ref in {repo}: {ref}")

        if path:
            result = self.git(["cat-file", "-t", f"{ref}:{path}"], repo=repo)
            if result.returncode != 0:
                self.die(f"no such path in {target}: {path}")
            kind = result.stdout.decode("utf-8", "surrogateescape").strip()
            if kind != "tree" and not allow_file:
                self.die(f"not a directory in {target}: {path}")

        treeish = ref if not path else f"{ref}:{path}"
        return Target(raw=target, repo=repo, ref=ref, path=path, treeish=treeish)

    def ls_tree(self, target: Target) -> bytes:
        """Return NUL-separated ls-tree records for *target*'s tree."""
        result = self.git(
            ["ls-tree", "-r", "-z", "--full-tree", target.treeish],
            repo=target.repo,
        )
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", "surrogateescape").strip()
            self.die(message or "git ls-tree failed")
        return result.stdout

    def load(self, target_text: str) -> Loaded:
        """Parse *target_text* and load all of its tree entries."""
        target = self.parse_target(target_text)
        entries: dict[str, Entry] = {}
        for record in self.ls_tree(target).split(b"\0"):
            if not record:
                continue
            meta, path_bytes = record.split(b"\t", 1)
            mode, _kind, oid = meta.split(b" ", 2)
            path = os.fsdecode(path_bytes)
            entries[path] = Entry(
                mode=mode.decode("ascii"),
                oid=oid.decode("ascii"),
            )
        return Loaded(target=target, entries=entries)

    def object_format(self, repo: str) -> str:
        """Return the object hash format used by *repo*."""
        result = self.git(["rev-parse", "--show-object-format"], repo=repo)
        if result.returncode != 0:
            return "sha1"
        value = result.stdout.decode("ascii", "replace").strip()
        return value or "sha1"

    def compare(
        self,
        a_text: str,
        b_text: str,
        detect_moves: bool = False,
    ) -> Comparison:
        """Compare two targets path by path."""
        a = self.load(a_text)
        fmt_a = self.object_format(a.target.repo)
        b = self.load(b_text)
        fmt_b = self.object_format(b.target.repo)

        if fmt_a != fmt_b:
            self.die(
                f"object formats differ: {a.target.raw} is {fmt_a}, "
                f"{b.target.raw} is {fmt_b}"
            )

        only_a: list[str] = []
        only_b: list[str] = []
        modified: list[str] = []
        mode_only: list[str] = []
        same_paths: list[str] = []

        for path, a_entry in a.entries.items():
            b_entry = b.entries.get(path)
            if b_entry is None:
                only_a.append(path)
            elif a_entry.oid != b_entry.oid:
                modified.append(path)
            elif a_entry.mode != b_entry.mode:
                mode_only.append(path)
            else:
                same_paths.append(path)
        for path in b.entries:
            if path not in a.entries:
                only_b.append(path)

        only_a = sort_paths(only_a)
        only_b = sort_paths(only_b)
        modified = sort_paths(modified)
        mode_only = sort_paths(mode_only)
        same_paths = sort_paths(same_paths)

        move_from: list[str] = []
        move_to: list[str] = []
        if detect_moves and only_a and only_b:
            a_by_oid: dict[str, str] = {}
            for path in only_a:
                oid = a.entries[path].oid
                if oid not in a_by_oid:
                    a_by_oid[oid] = path

            paired_a: set[str] = set()
            paired_b: set[str] = set()
            to_by_from: dict[str, str] = {}
            for path_b in only_b:
                oid_b = b.entries[path_b].oid
                path_a = a_by_oid.get(oid_b)
                if path_a is not None and path_a not in paired_a:
                    paired_a.add(path_a)
                    paired_b.add(path_b)
                    to_by_from[path_a] = path_b

            only_a = [path for path in only_a if path not in paired_a]
            only_b = [path for path in only_b if path not in paired_b]
            for path_a in sort_paths(to_by_from):
                move_from.append(path_a)
                move_to.append(to_by_from[path_a])

        return Comparison(
            a=a,
            b=b,
            only_a=only_a,
            only_b=only_b,
            modified=modified,
            mode_only=mode_only,
            same_paths=same_paths,
            move_from=move_from,
            move_to=move_to,
        )

    def write_blob(self, repo: str, entry: Entry, destination: str) -> None:
        """Materialize one tree entry, preserving executable bits and symlinks."""
        parent = os.path.dirname(destination)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if entry.mode == "120000":
            result = self.git(["cat-file", "blob", entry.oid], repo=repo)
            if result.returncode != 0:
                message = result.stderr.decode("utf-8", "surrogateescape").strip()
                self.die(message or f"cannot read object {entry.oid}")
            os.symlink(result.stdout, os.fsencode(destination))
        elif entry.mode == "160000":
            return
        else:
            result = self.git(["cat-file", "blob", entry.oid], repo=repo)
            if result.returncode != 0:
                message = result.stderr.decode("utf-8", "surrogateescape").strip()
                self.die(message or f"cannot read object {entry.oid}")
            with open(destination, "wb") as handle:
                handle.write(result.stdout)
            if entry.mode != "100755":
                return
            os.chmod(destination, 0o755)
