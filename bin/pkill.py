#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""Signal the PIDs selected by pgrep.py.

pkill.py is a small wrapper around pgrep.py: every selection option (pattern,
age filters, --uid, --ppid, --fzf, ...) is handled there, and this script only
adds the signal and the pkill-specific output flags.

Examples:

  pkill.py -f ffmpeg
  pkill.py -d+1h -f ffmpeg
  pkill.py --max-age 30s -f 'python .*worker'
  pkill.py -9 --max-age 5m -f 'chrome'
  pkill.py --dry-run -f yt-dlp
  pkill.py -c -f ffmpeg
  pkill.py                       # pick PIDs with fzf, then TERM them

Run `pgrep.py --help` for the selection filters.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pgrep

__version__ = "0.1.0"


def split_double_dash(argv: list[str]) -> tuple[list[str], list[str]]:
    try:
        index = argv.index("--")
    except ValueError:
        return argv, []
    return argv[:index], argv[index:]


def insert_before_double_dash(argv: list[str], extra: list[str]) -> list[str]:
    try:
        index = argv.index("--")
    except ValueError:
        return [*argv, *extra]
    return [*argv[:index], *extra, *argv[index:]]


def parse_pids(output: str) -> list[int]:
    pids: list[int] = []
    seen: set[int] = set()
    for line in output.splitlines():
        fields = line.split(maxsplit=1)
        if not fields:
            continue
        try:
            pid = int(fields[0])
        except ValueError:
            continue
        if pid == os.getpid() or pid in seen:
            continue
        seen.add(pid)
        pids.append(pid)
    return pids


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pkill",
        description=__doc__,
        formatter_class=argparse.RawTextHelpFormatter,
        allow_abbrev=False,
        epilog="Selection filters are passed to pgrep.py; run `pgrep.py --help`.",
    )
    parser.add_argument(
        "--signal", default="TERM", metavar="SIG", help="signal to send"
    )
    parser.add_argument(
        "-e", "--echo", action="store_true", help="echo killed processes"
    )
    parser.add_argument(
        "-m", "--mrelease", action="store_true", help="release memory after signaling"
    )
    parser.add_argument(
        "-q", "--queue", metavar="VALUE", help="integer value to send with the signal"
    )
    parser.add_argument(
        "-c", "--count", action="store_true", help="print a count instead of signaling"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print selected PIDs and commands"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    before_double_dash, after_double_dash = split_double_dash(raw_args)
    before_double_dash = pgrep.expand_signal_arguments(before_double_dash)
    args, pgrep_args = parser.parse_known_args(before_double_dash)

    try:
        pgrep.signal_number(args.signal)
    except ValueError as error:
        parser.error(str(error))

    extra: list[str] = []
    if args.dry_run:
        extra.append("-a")
    extra.extend(["--signal", args.signal])

    pgrep_args = insert_before_double_dash(pgrep_args, extra) + after_double_dash
    pgrep_script = Path(__file__).resolve().with_name("pgrep.py")
    result = subprocess.run(
        [sys.executable, str(pgrep_script), *pgrep_args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        if result.stderr:
            sys.stderr.write(result.stderr)
        return result.returncode or 1

    if args.dry_run:
        lines: list[str] = []
        for line in result.stdout.splitlines():
            fields = line.split(maxsplit=1)
            if not fields:
                continue
            try:
                pid = int(fields[0])
            except ValueError:
                continue
            if pid == os.getpid():
                continue
            lines.append(line)
        for line in lines:
            print(line)
        return 0 if lines else 1

    pids = parse_pids(result.stdout)
    if args.count:
        print(len(pids))
        return 0 if pids else 1
    if not pids:
        return 1

    pkill_command = [pgrep.procps_tool("pkill"), "--signal", args.signal]
    if args.echo:
        pkill_command.append("-e")
    if args.mrelease:
        pkill_command.append("-m")
    if args.queue is not None:
        pkill_command.extend(["-q", args.queue])
    pkill_command.extend(["-p", ",".join(map(str, pids)), ".*"])

    return subprocess.run(pkill_command, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
