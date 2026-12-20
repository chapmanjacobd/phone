"""Shared target resolution for git-diff-divergent and git-log-divergent."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence


class DivergentError(Exception):
    """A fatal error for git-diff-divergent or git-log-divergent."""


def die(name: str, message: str) -> None:
    """Raise a command-prefixed error."""
    raise DivergentError(f"{name}: {message}")


def git(
    args: Sequence[str],
    *,
    capture: bool = True,
    merged: bool = False,
    input: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run git, capturing output or inheriting stdio when requested."""
    command = ["git", *args]
    if merged:
        return subprocess.run(
            command,
            input=input,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
    if capture:
        return subprocess.run(
            command,
            input=input,
            capture_output=True,
            check=False,
        )
    return subprocess.run(command, input=input, check=False)


def text(data: bytes) -> str:
    """Decode command output and strip trailing newlines like $()."""
    return data.decode("utf-8", "surrogateescape").rstrip("\n")


def default_target() -> str | None:
    """Return the first available default branch candidate."""
    for ref in (
        "origin/HEAD",
        "origin/main",
        "origin/master",
        "main",
        "master",
    ):
        result = git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
        if result.returncode != 0:
            continue
        if ref == "origin/HEAD":
            resolved = git(
                ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "origin/HEAD"]
            )
            if resolved.returncode != 0:
                continue
            return text(resolved.stdout)
        return ref
    return None


def resolve_target(name: str, branch: str, target: str | None) -> str:
    """Resolve an explicit target or fall back to upstream/default branch."""
    if target:
        result = git(["rev-parse", "--verify", "--quiet", f"{target}^{{commit}}"])
        if result.returncode != 0:
            die(name, f"cannot resolve '{target}' to a commit")
        return target

    upstream = git(["rev-parse", "--verify", "--quiet", "@{u}^{commit}"])
    if upstream.returncode == 0:
        result = git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
        if result.returncode != 0:
            sys.stderr.buffer.write(result.stderr)
            raise SystemExit(result.returncode)
        return text(result.stdout)

    resolved = default_target()
    if resolved is None:
        die(
            name,
            f"no upstream for {branch} and no default branch to compare against",
        )
    print(
        f"note: no upstream for {branch}, comparing against {resolved}",
        file=sys.stderr,
    )
    return resolved
