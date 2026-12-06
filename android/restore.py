#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Replay the tracked Android configuration on a fresh phone.

Without ``--apply`` this prints the shell commands and changes nothing:

    python3 android/restore.py

After installing the missing apps, apply the rest:

    python3 android/restore.py --apply

Restoring the settings is deliberately selective. Only keys listed in
android/allowlist.py are applied, Wi-Fi passwords are never available, and
display resolution overrides are left alone because they are device-specific.
"""

from __future__ import annotations

import argparse
import logging
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from allowlist import MANAGED_SETTINGS, ROLES, SETTINGS
from snapshot import (
    PACKAGE_PATTERN,
    SnapshotError,
    run_remote,
    unescape_tsv,
)

LOGGER = logging.getLogger(__name__)

DEFAULT_INPUT = Path(__file__).resolve().parent / "tracked"

OPT_IN_CATEGORIES = ("packages",)

DEFAULT_CATEGORIES = (
    "settings",
    "roles",
    "tiles",
)

CATEGORIES = OPT_IN_CATEGORIES + DEFAULT_CATEGORIES


class RestoreError(RuntimeError):
    """Raised when a tracked snapshot cannot be replayed."""


@dataclass(frozen=True)
class Step:
    """One shell command in the restore plan."""

    category: str
    command: str


@dataclass(frozen=True)
class Result:
    """Outcome of one command in an applied plan."""

    step: Step
    returncode: int | None


def read_rows(path: Path) -> list[list[str]]:
    """Read a TSV file, unescaping each field."""
    if not path.exists():
        return []
    rows: list[list[str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        rows.append([unescape_tsv(field) for field in line.split("\t")])
    return rows


def read_lines(path: Path) -> list[str]:
    """Read a one-value-per-line file."""
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line]


def _package_commands(tracked: Path) -> list[Step]:
    steps = [
        Step("packages", f"pm disable-user --user 0 {shlex.quote(package)}")
        for package in read_lines(tracked / "apps-disabled.txt")
        if PACKAGE_PATTERN.fullmatch(package)
    ]
    steps.extend(
        Step(
            "packages",
            f"pm uninstall -k --user 0 {shlex.quote(package)}",
        )
        for package in read_lines(tracked / "apps-system-uninstalled.txt")
        if PACKAGE_PATTERN.fullmatch(package)
    )
    return steps


def _settings_commands(tracked: Path) -> list[Step]:
    steps: list[Step] = []
    for namespace in ("system", "secure", "global"):
        allowed = set(SETTINGS[namespace])
        for row in read_rows(tracked / f"settings-{namespace}.tsv"):
            if len(row) != 2:
                continue
            key, value = row
            if key not in allowed or (namespace, key) in MANAGED_SETTINGS:
                continue
            if value == "null":
                steps.append(
                    Step(
                        "settings",
                        f"settings delete {namespace} {shlex.quote(key)}",
                    )
                )
            else:
                steps.append(
                    Step(
                        "settings",
                        f"settings put {namespace} "
                        f"{shlex.quote(key)} {shlex.quote(value)}",
                    )
                )
    return steps


def _role_commands(tracked: Path) -> list[Step]:
    steps: list[Step] = []
    for row in read_rows(tracked / "roles.tsv"):
        if len(row) != 3:
            continue
        user, role, package = row
        if (
            not user.isdigit()
            or role not in ROLES
            or not PACKAGE_PATTERN.fullmatch(package)
        ):
            continue
        steps.append(
            Step(
                "roles",
                f"cmd role add-role-holder --user {user} "
                f"{shlex.quote(role)} {shlex.quote(package)}",
            )
        )
    return steps


def _tile_commands(tracked: Path) -> list[Step]:
    tiles = read_lines(tracked / "quick-settings-tiles.txt")
    if not tiles:
        return []
    return [
        Step(
            "tiles",
            "cmd statusbar set-tiles " + shlex.quote(",".join(tiles)),
        )
    ]


def build_plan(tracked: Path, *, only: set[str] | None = None) -> list[Step]:
    """Return the commands needed to replay *tracked*."""
    selected = set(DEFAULT_CATEGORIES) if only is None else set(only)
    unknown = selected - set(CATEGORIES)
    if unknown:
        raise RestoreError(
            "unknown categories: " + ", ".join(sorted(unknown))
        )

    builders = {
        "packages": _package_commands,
        "settings": _settings_commands,
        "roles": _role_commands,
        "tiles": _tile_commands,
    }
    steps: list[Step] = []
    for category in CATEGORIES:
        if category in selected:
            steps.extend(builders[category](tracked))
    return steps


def build_script(steps: list[Step]) -> str:
    """Return one shell script that runs *steps* and reports each status."""
    lines = ["set +e"]
    for index, step in enumerate(steps):
        lines.append(f"printf '\\n@@STEP %s\\n' {index}")
        lines.append(step.command)
        lines.append(f"printf '\\n@@RC %s %s\\n' {index} $?")
    return "\n".join(lines) + "\n"


def run_plan(
    steps: list[Step],
    run=subprocess.run,
) -> list[Result]:
    """Run *steps* in one shell invocation and return per-step results."""
    if not steps:
        return []
    script = build_script(steps)
    completed = run(script)
    returncodes: dict[int, int] = {}
    for line in ((completed.stdout or "") + (completed.stderr or "")).splitlines():
        match = re.search(r"@@RC (\d+) (\d+)", line)
        if match:
            returncodes[int(match.group(1))] = int(match.group(2))
    return [
        Result(step=step, returncode=returncodes.get(index))
        for index, step in enumerate(steps)
    ]


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="tracked snapshot directory (default: %(default)s)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="run the commands instead of printing them",
    )
    parser.add_argument(
        "--only",
        default="default",
        help="comma-separated categories (default: all except packages; "
        "use all for every category)",
    )
    parser.add_argument(
        "--ssh",
        metavar="HOST",
        help="run rish on HOST over SSH instead of locally",
    )
    parser.add_argument(
        "--rish",
        default="rish",
        help="rish executable (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="seconds to wait for the Android shell (default: %(default)s)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="print each command and its output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Print or apply the tracked restore plan."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
    )

    only = None
    if args.only not in ("", "default"):
        only = {part.strip() for part in args.only.split(",") if part.strip()}
        if "all" in only:
            only = set(CATEGORIES)

    try:
        steps = build_plan(args.input, only=only)
    except RestoreError as error:
        print(f"restore: {error}", file=sys.stderr)
        return 2

    if not steps:
        print("restore: no commands; nothing to do", file=sys.stderr)
        return 0

    if not args.apply:
        for step in steps:
            print(step.command)
        print(
            f"dry run: {len(steps)} commands; pass --apply to execute",
            file=sys.stderr,
        )
        return 0

    try:
        results = run_plan(
            steps,
            lambda script: run_remote(
                script,
                ssh_host=args.ssh,
                rish=args.rish,
                timeout=args.timeout,
            ),
        )
    except SnapshotError as error:
        print(f"restore: {error}", file=sys.stderr)
        return 1

    failures = [result for result in results if result.returncode != 0]
    if args.verbose:
        for result in results:
            print(f"{result.returncode}\t{result.step.command}")
    if failures:
        for result in failures:
            print(
                f"restore: exit {result.returncode}: {result.step.command}",
                file=sys.stderr,
            )
        return 1

    print(f"applied {len(results)} commands")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
