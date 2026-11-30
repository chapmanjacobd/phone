#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Reboot the phone when it has been up for a whole number of days.

Tasker's Time context can repeat every few minutes or hours, but not every few
days. A daily 05:00 profile instead calls this helper, which compares the boot
date with today's date and reboots only once the phone has crossed the
requested number of calendar days. Rebooting resets the uptime, so the next
cycle starts at the next 05:00 check.

The reboot goes through Shizuku's ``rish`` shell, whose ADB identity may reboot
the device without root. Tasker passes its ``%UPS`` value so the helper does
not have to read ``/proc/uptime`` itself; manual runs use ``CLOCK_BOOTTIME``,
which Android also exposes without reading that restricted file.

When Shizuku is not running, the helper does not pretend to reboot. It exits
with status 2 and prints ``needs-user`` so Tasker can open the Google Play
system update screen and let the user restart the phone.

The helper prints one Tasker-friendly line::

    ok|uptime 2d 1h|booted 2 days ago|limit 3d
    would-reboot|uptime 3d 0h|booted 3 days ago|limit 3d
    reboot|uptime 3d 0h|booted 3 days ago|limit 3d
    needs-user|uptime 3d 0h|booted 3 days ago|limit 3d|Shizuku is not running
    error|reboot|reboot exited 1

``--dry-run`` reports whether a reboot is due without sending it.

Examples
--------
>>> boot_date(datetime(2026, 1, 4, 5, 0), 3 * 86400).isoformat()
'2026-01-01'
>>> is_due(datetime(2026, 1, 4, 5, 0), 2 * 86400)
False
>>> is_due(datetime(2026, 1, 4, 5, 0), 3 * 86400)
True
>>> format_uptime(90061)
'1d 1h'
"""

from __future__ import annotations

import argparse
import logging
import shlex
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

LOGGER = logging.getLogger("reboot_if_due")

DEFAULT_DAYS = 3
DEFAULT_UPTIME = Path("/proc/uptime")
DEFAULT_TIMEOUT = 30.0
SECONDS_PER_DAY = 24 * 60 * 60


def read_uptime(path: Path = DEFAULT_UPTIME) -> float:
    """Return the uptime in seconds from a ``/proc/uptime``-style file.

    Android denies Termux access to ``/proc/uptime``, so the command line uses
    :func:`current_uptime` instead. This reader is for tests and for systems
    where the file is readable.

    Examples
    --------
    >>> from tempfile import NamedTemporaryFile
    >>> handle = NamedTemporaryFile("w", suffix=".uptime", delete=False)
    >>> _ = handle.write("259200.42 1000000.00\\n")
    >>> handle.close()
    >>> read_uptime(Path(handle.name))
    259200.42
    >>> Path(handle.name).unlink()
    """
    return float(path.read_text(encoding="utf-8").split()[0])


def current_uptime() -> float:
    """Return seconds since boot, including deep sleep, without /proc.

    ``CLOCK_BOOTTIME`` is the same clock Android and Tasker use, and unlike
    ``/proc/uptime`` it is readable from Termux.

    Examples
    --------
    >>> current_uptime() >= 0
    True
    """
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    if clock is not None:
        try:
            return time.clock_gettime(clock)
        except OSError:
            pass
    return read_uptime()


def boot_date(now: datetime, uptime_seconds: float) -> date:
    """Return the local date on which the current boot started.

    Examples
    --------
    >>> boot_date(datetime(2026, 1, 4, 5, 0), 86400).isoformat()
    '2026-01-03'
    """
    return (now - timedelta(seconds=uptime_seconds)).date()


def days_since_boot(now: datetime, uptime_seconds: float) -> int:
    """Return how many calendar days have started since the last boot.

    Examples
    --------
    >>> days_since_boot(datetime(2026, 1, 4, 5, 0), 2 * 86400)
    2
    """
    return (now.date() - boot_date(now, uptime_seconds)).days


def is_due(now: datetime, uptime_seconds: float, days: int = DEFAULT_DAYS) -> bool:
    """Return whether the phone has crossed *days* calendar days since boot.

    Examples
    --------
    >>> is_due(datetime(2026, 1, 4, 5, 0), 3 * 86400 - 1)
    True
    """
    return days_since_boot(now, uptime_seconds) >= days


def format_uptime(seconds: float) -> str:
    """Format an uptime as a short day/hour or hour/minute string.

    Examples
    --------
    >>> format_uptime(59)
    '0m'
    >>> format_uptime(3600)
    '1h 0m'
    """
    total_minutes = int(seconds // 60)
    days, remainder = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def find_rish() -> str | None:
    """Return the rish executable, including Termux's ``$HOME/bin`` fallback."""
    found = shutil.which("rish")
    if found:
        return found
    candidate = Path.home() / "bin" / "rish"
    return str(candidate) if candidate.is_file() else None


def shizuku_available(timeout: float = 5.0) -> bool:
    """Return whether rish can reach a running Shizuku server.

    ``rish`` is installed even when the Shizuku service is stopped, so checking
    for the binary alone would make the helper claim it can reboot when it
    cannot. A trivial remote command tells the two cases apart.
    """
    rish = find_rish()
    if rish is None:
        return False
    try:
        result = subprocess.run(
            [rish, "-c", "true"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        LOGGER.debug("rish is not usable: %s", result.stdout.strip())
        return False
    return True


def reboot(
    *, shell: str | None = None, timeout: float = DEFAULT_TIMEOUT
) -> tuple[bool, str]:
    """Reboot through a shell that has Android's reboot permission.

    *shell* is a prefix such as ``"rish -c"`` or ``"su -c"``. Without it the
    helper looks for rish, because the Termux user cannot reboot on its own.
    """
    if shell:
        command = [*shlex.split(shell), "reboot"]
    else:
        rish = find_rish()
        if rish is None:
            return False, "rish is not installed (is Shizuku set up?)"
        command = [rish, "-c", "reboot"]

    LOGGER.debug("running %s", " ".join(command))
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)

    output = result.stdout.strip()
    if result.returncode != 0:
        return False, output or f"reboot exited {result.returncode}"
    return True, output


def cmd_check(args: argparse.Namespace) -> int:
    """Report whether a reboot is due, and reboot unless this is a dry run."""
    now = datetime.now()
    try:
        uptime = args.uptime if args.uptime is not None else current_uptime()
    except (OSError, ValueError) as error:
        print(f"error|uptime|{error}")
        return 1

    age = days_since_boot(now, uptime)
    uptime_text = format_uptime(uptime)
    limit_text = f"booted {age} days ago|limit {args.days}d"

    if not is_due(now, uptime, args.days):
        print(f"ok|uptime {uptime_text}|{limit_text}")
        return 0
    if args.dry_run:
        print(f"would-reboot|uptime {uptime_text}|{limit_text}")
        return 0
    if args.shell is None and not shizuku_available():
        print(f"needs-user|uptime {uptime_text}|{limit_text}|Shizuku is not running")
        return 2

    ok, message = reboot(shell=args.shell, timeout=args.timeout)
    if not ok:
        print(f"error|reboot|{message}")
        return 1
    print(f"reboot|uptime {uptime_text}|{limit_text}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Reboot the phone after it has been up for several days."
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="reboot if the uptime limit is due")
    check.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help="calendar days after boot before rebooting (default: %(default)s)",
    )
    check.add_argument(
        "--uptime",
        type=float,
        help="uptime seconds; defaults to CLOCK_BOOTTIME or /proc/uptime",
    )
    check.add_argument(
        "--shell",
        help="reboot shell prefix, e.g. 'rish -c' or 'su -c'",
    )
    check.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    check.add_argument(
        "--dry-run",
        action="store_true",
        help="report whether a reboot is due without rebooting",
    )
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check" and args.days < 1:
        parser.error("--days must be at least 1")

    level = logging.WARNING
    if args.verbose == 1:
        level = logging.INFO
    elif args.verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
