#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""Block third-party background wake locks.

A background full wake lock with ``ACQUIRE_CAUSES_WAKEUP`` can light the screen
even when heads-up notifications and MIUI's notification wake policy are off.
Push SDKs (Meetup's and Too Good To Go's Braze SDK, for example) take one when
they post a notification. HyperOS does not honour ``WAKE_LOCK=foreground`` for
these locks, so this helper sets the ``WAKE_LOCK`` AppOp to ``ignore`` for every
third-party package. The app can still post the notification with its sound and
vibration, but it cannot hold a wake lock or light the screen.

Packages that need background wake locks (alarms, music, automation) go in
``app-wake-lock-allowlist.txt``. This helper restores allowlisted packages that
were previously set to ``ignore`` or ``foreground``, so adding an app to the
allowlist is enough to undo the restriction. Explicit ``deny`` modes are left
alone.

Run ``scan`` to see the plan, or ``apply`` to change the phone.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from tasker_common import collect, configure_logging

LOGGER = logging.getLogger("app_wake_locks")

WAKE_LOCK_OP = "WAKE_LOCK"
IGNORE = "ignore"
LEGACY = "foreground"
DEFAULT = "default"
ALLOWLIST_NAME = "app-wake-lock-allowlist.txt"
PACKAGE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]*\Z")

_PACKAGES_MARKER = "##PACKAGES"
_MODES_MARKER = "##MODES"
_DONE_MARKER = "##DONE"


def default_allowlist_path() -> Path:
    """Return the tracked allowlist next to this script."""
    return Path(__file__).with_name(ALLOWLIST_NAME)


def default_log_path() -> Path:
    """Return the append-only policy log under the Tasker state directory."""
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home) if state_home else Path.home() / ".local" / "state"
    return base / "tasker" / "app-wake-locks.jsonl"


@dataclass(frozen=True)
class Modes:
    """Packages that already have a non-default WAKE_LOCK mode."""

    ignore: frozenset[str] = frozenset()
    deny: frozenset[str] = frozenset()
    foreground: frozenset[str] = frozenset()

    @property
    def stricter(self) -> frozenset[str]:
        """Return packages the policy must not loosen."""
        return self.deny


@dataclass(frozen=True)
class Plan:
    """The packages the next apply pass will patch or restore."""

    patch: tuple[str, ...]
    restore: tuple[str, ...]
    third_party: int
    allowlisted: int
    stricter: int

    @property
    def changes(self) -> int:
        return len(self.patch) + len(self.restore)


def parse_packages(text: str) -> set[str]:
    """Return package names from ``pm list packages`` output.

    Examples
    --------
    >>> sorted(parse_packages("package:com.foo\\npackage:com.bar\\n"))
    ['com.bar', 'com.foo']
    >>> parse_packages("WARNING: no packages\\n")
    set()
    """
    packages: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("package:"):
            continue
        package = line.removeprefix("package:").strip()
        if PACKAGE_RE.fullmatch(package):
            packages.add(package)
        else:
            LOGGER.warning("ignoring invalid package name %r", package)
    return packages


def load_allowlist(path: Path) -> frozenset[str]:
    """Read one package name per line, ignoring blanks and ``#`` comments."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read {path}: {error}") from error

    packages: set[str] = set()
    for number, raw in enumerate(lines, start=1):
        value = raw.split("#", 1)[0].strip()
        if not value:
            continue
        if not PACKAGE_RE.fullmatch(value):
            raise ValueError(f"{path}:{number}: not a package name: {value!r}")
        packages.add(value)
    return frozenset(packages)


def parse_section(text: str, marker: str) -> set[str]:
    """Return package lines between *marker* and the next ``##`` marker."""
    packages: set[str] = set()
    inside = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("##"):
            inside = line == marker
            continue
        if inside and PACKAGE_RE.fullmatch(line):
            packages.add(line)
    return packages


def parse_modes(text: str) -> Modes:
    """Return the explicit WAKE_LOCK modes reported by ``cmd appops``."""
    return Modes(
        foreground=frozenset(parse_section(text, "##FOREGROUND")),
        ignore=frozenset(parse_section(text, "##IGNORE")),
        deny=frozenset(parse_section(text, "##DENY")),
    )


def plan(packages: set[str], allowlist: frozenset[str], modes: Modes) -> Plan:
    """Return the patch and restore lists for *packages*.

    Examples
    --------
    >>> plan(
    ...     {"com.example.offender", "com.android.deskclock"},
    ...     frozenset({"com.android.deskclock"}),
    ...     Modes(ignore=frozenset({"com.android.deskclock"})),
    ... ).patch
    ('com.example.offender',)
    >>> plan(
    ...     {"com.example.offender", "com.android.deskclock"},
    ...     frozenset({"com.android.deskclock"}),
    ...     Modes(ignore=frozenset({"com.android.deskclock"})),
    ... ).restore
    ('com.android.deskclock',)
    """
    patch = tuple(
        sorted(
            package
            for package in packages
            if package not in allowlist
            and package not in modes.ignore
            and package not in modes.stricter
        )
    )
    restore = tuple(
        sorted(
            package
            for package in packages
            if package in allowlist
            and (package in modes.ignore or package in modes.foreground)
        )
    )
    return Plan(
        patch=patch,
        restore=restore,
        third_party=len(packages),
        allowlisted=len(packages & allowlist),
        stricter=len(packages & (modes.stricter - allowlist)),
    )


def packages_script() -> str:
    """Return the shell script that lists third-party packages."""
    return f"echo '{_PACKAGES_MARKER}'\npm list packages -3 2>&1 || true\n"


def modes_script() -> str:
    """Return the shell script that reports explicit WAKE_LOCK modes."""
    lines = [f"echo '{_MODES_MARKER}'"]
    for mode in (LEGACY, IGNORE, "deny"):
        lines.append(f"echo '##{mode.upper()}'")
        lines.append(f"cmd appops query-op {WAKE_LOCK_OP} {mode} 2>&1 || true")
    return "\n".join(lines) + "\n"


def changes_script(changes: Plan) -> str:
    """Return the shell script that applies *changes* and reports each result."""
    lines: list[str] = []
    for package in changes.patch:
        lines.append(_change_line(package, IGNORE, "patched"))
    for package in changes.restore:
        lines.append(_change_line(package, DEFAULT, "restored"))
    lines.append(f"echo '{_DONE_MARKER}'")
    return "\n".join(lines) + "\n"


def _change_line(package: str, mode: str, label: str) -> str:
    quoted = shlex.quote(package)
    return (
        f"if cmd appops set {quoted} {WAKE_LOCK_OP} {mode} >/dev/null 2>&1; then "
        f"echo '{label}|{package}'; "
        f"else echo 'error|{label}|{package}'; fi"
    )


def collect_script(script: str, marker: str, shell: str | None) -> str:
    """Run *script* through rish or the supplied shell, requiring *marker*."""
    output, diagnostic = collect(
        script,
        shell=shell,
        timeout=120.0,
        marker=marker,
        rish_first=True,
        missing_hint="no Android shell data (is Shizuku running?)",
    )
    if not output:
        raise RuntimeError(diagnostic or "no output")
    return output


def append_log(path: Path, record: dict[str, object]) -> None:
    """Append one JSON record to the policy log, without failing the pass."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError as error:
        LOGGER.warning("could not write %s: %s", path, error)


def read_plan(shell: str | None, allowlist_path: Path) -> tuple[Plan, set[str], Modes]:
    """Return the current plan, the packages, and their explicit modes."""
    allowlist = load_allowlist(allowlist_path)
    packages = parse_packages(
        collect_script(packages_script(), _PACKAGES_MARKER, shell)
    )
    if not packages:
        raise RuntimeError("no third-party packages")
    modes = parse_modes(collect_script(modes_script(), _MODES_MARKER, shell))
    return plan(packages, allowlist, modes), packages, modes


def last_success(log_path: Path, max_bytes: int = 262_144) -> float | None:
    """Return the newest successful real apply time in the policy log.

    Only the tail of the append-only log is read. A success older than
    *max_bytes* is treated as missing, which makes the caller run the policy;
    a repeated apply is idempotent.
    """
    try:
        with log_path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - max_bytes)
            handle.seek(start)
            data = handle.read()
    except OSError:
        return None

    lines = data.decode("utf-8", errors="replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]

    newest: float | None = None
    for raw in lines:
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("dry_run"):
            continue
        if record.get("errors"):
            continue
        at = record.get("at")
        if isinstance(at, (int, float)):
            newest = max(newest or 0.0, float(at))
    return newest


def due_at(now: float, hour: int) -> float:
    """Return the most recent local *hour*:00 at or before *now*.

    Examples
    --------
    >>> from datetime import datetime
    >>> due_at(datetime(2026, 12, 3, 23, 5).timestamp(), 23) == (
    ...     datetime(2026, 12, 3, 23, 0).timestamp()
    ... )
    True
    >>> due_at(datetime(2026, 12, 3, 22, 59).timestamp(), 23) == (
    ...     datetime(2026, 12, 2, 23, 0).timestamp()
    ... )
    True
    """
    target = datetime.fromtimestamp(now).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    if target.timestamp() > now:
        target -= timedelta(days=1)
    return target.timestamp()


def apply_if_due(
    *,
    shell: str | None,
    allowlist_path: Path,
    log_path: Path,
    hour: int = 23,
) -> int:
    """Apply the policy when the current day's *hour* has passed."""
    now = time.time()
    target = due_at(now, hour)
    last = last_success(log_path)
    if last is not None and last >= target:
        when = datetime.fromtimestamp(last).isoformat(timespec="minutes")
        print(f"summary|skipped=not_due|last_success={when}")
        return 0
    return apply(
        shell=shell,
        allowlist_path=allowlist_path,
        log_path=log_path,
        dry_run=False,
    )


def summary_line(
    changes: Plan,
    *,
    dry_run: bool,
    patched: list[str] | None = None,
    restored: list[str] | None = None,
    errors: list[str] | None = None,
) -> str:
    """Return one Tasker-friendly summary line."""
    if dry_run:
        return (
            f"summary|would_patch={len(changes.patch)}"
            f"|would_restore={len(changes.restore)}"
            f"|allowlisted={changes.allowlisted}"
            f"|third_party={changes.third_party}"
        )
    return (
        f"summary|patched={len(patched or [])}"
        f"|restored={len(restored or [])}"
        f"|errors={len(errors or [])}"
        f"|third_party={changes.third_party}"
    )


def apply(
    *,
    shell: str | None,
    allowlist_path: Path,
    log_path: Path,
    dry_run: bool,
    details: bool = False,
) -> int:
    """Apply the wake-lock policy, returning a shell-style status."""
    try:
        changes, _, _ = read_plan(shell, allowlist_path)
    except (RuntimeError, ValueError) as error:
        print(f"error|policy|{error}")
        return 1

    if dry_run:
        if details:
            for package in changes.patch:
                print(f"would-patch|{package}")
            for package in changes.restore:
                print(f"would-restore|{package}")
        print(summary_line(changes, dry_run=True))
        append_log(
            log_path,
            {
                "at": time.time(),
                "dry_run": True,
                "patch": list(changes.patch),
                "restore": list(changes.restore),
                "errors": [],
                "allowlisted": changes.allowlisted,
                "third_party": changes.third_party,
            },
        )
        return 0

    patched: list[str] = []
    restored: list[str] = []
    errors: list[str] = []
    if changes.changes:
        try:
            output = collect_script(changes_script(changes), _DONE_MARKER, shell)
        except RuntimeError as error:
            print(f"error|appops|{error}")
            return 1

        for raw in output.splitlines():
            line = raw.strip()
            if line.startswith("patched|"):
                patched.append(line.split("|", 1)[1])
            elif line.startswith("restored|"):
                restored.append(line.split("|", 1)[1])
            elif line.startswith("error|"):
                errors.append(line)

    for line in errors:
        print(line)
    print(
        summary_line(
            changes,
            dry_run=False,
            patched=patched,
            restored=restored,
            errors=errors,
        )
    )
    append_log(
        log_path,
        {
            "at": time.time(),
            "dry_run": False,
            "patch": list(changes.patch),
            "restore": list(changes.restore),
            "patched": patched,
            "restored": restored,
            "errors": errors,
            "allowlisted": changes.allowlisted,
            "third_party": changes.third_party,
        },
    )
    return 1 if errors else 0


def scan(*, shell: str | None, allowlist_path: Path) -> int:
    """Print the current package modes and the planned changes."""
    try:
        changes, packages, modes = read_plan(shell, allowlist_path)
        allowlist = load_allowlist(allowlist_path)
    except (RuntimeError, ValueError) as error:
        print(f"error|policy|{error}")
        return 1

    for package in sorted(packages & allowlist):
        print(f"allowlisted|{package}")
    for package in sorted((packages & modes.ignore) - allowlist):
        print(f"ignored|{package}")
    for package in sorted((packages & modes.foreground) - allowlist):
        print(f"foreground|{package}")
    for package in sorted((packages & modes.deny) - allowlist):
        print(f"deny|{package}")
    for package in changes.patch:
        print(f"would-patch|{package}")
    for package in changes.restore:
        print(f"would-restore|{package}")
    print(summary_line(changes, dry_run=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Keep third-party background wake locks from lighting the screen."
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    parser.add_argument(
        "--shell",
        help="shell prefix, e.g. 'rish -c' (default: rish, then sh)",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=default_allowlist_path(),
        help="packages that keep normal wake locks (default: %(default)s)",
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=default_log_path(),
        help="append-only policy log (default: %(default)s)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan", help="show the current plan without changing anything"
    )
    scan_parser.set_defaults(func=cmd_scan)

    apply_parser = subparsers.add_parser("apply", help="set or restore WAKE_LOCK modes")
    apply_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report the plan without changing any AppOp",
    )
    apply_parser.add_argument(
        "--details",
        action="store_true",
        help="list each package with --dry-run",
    )
    apply_parser.set_defaults(func=cmd_apply)

    due_parser = subparsers.add_parser(
        "apply-if-due",
        help="apply once per day, after the given local hour",
    )
    due_parser.add_argument(
        "--hour",
        type=int,
        default=23,
        help="local hour (0-23) after which the daily run happens (default: %(default)s)",
    )
    due_parser.set_defaults(func=cmd_apply_if_due)
    return parser


def cmd_scan(args: argparse.Namespace) -> int:
    """Run the ``scan`` subcommand."""
    return scan(shell=args.shell, allowlist_path=args.allowlist)


def cmd_apply(args: argparse.Namespace) -> int:
    """Run the ``apply`` subcommand."""
    return apply(
        shell=args.shell,
        allowlist_path=args.allowlist,
        log_path=args.log,
        dry_run=args.dry_run,
        details=args.details,
    )


def cmd_apply_if_due(args: argparse.Namespace) -> int:
    """Run the ``apply-if-due`` subcommand."""
    if not 0 <= args.hour <= 23:
        print("error|hour|must be between 0 and 23")
        return 2
    return apply_if_due(
        shell=args.shell,
        allowlist_path=args.allowlist,
        log_path=args.log,
        hour=args.hour,
    )


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    args = build_parser().parse_args(argv)
    configure_logging(args)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
