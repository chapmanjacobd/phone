#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""pgrep with process-age filters that use lb's duration syntax.

This is a thin wrapper around pgrep. It adds the filters pgrep does not have
(a maximum age, and the richer `lb -d` interface) and forwards the rest of
pgrep's selection options. With no pattern it opens fzf and prints the selected
PIDs, so it also replaces `ps.fzf`. Use pkill.py to signal the selected PIDs.

The wrapper never selects itself or its ancestors unless ancestors are
explicitly allowed.

Age syntax follows `lb --duration`/`-d`:

  -d 5m       exactly 5 minutes (rarely useful for process age)
  -d-5m      at most 5 minutes
  -d+5m      at least 5 minutes
  -d 5m%10   between 4.5 and 5.5 minutes
  -d+1h -d-6h   at least 1 hour and at most 6 hours

A bare number defaults to minutes, just like lb. `--min-age` and `--max-age`
take plain durations (also lb syntax) and are inclusive:

  --min-age 1h --max-age 6h

Examples:

  pgrep.py -d+1h -f ffmpeg
  pgrep.py --max-age 30s --min-age 5s -f 'python .*worker'
  pgrep.py --uid "$USER" --state S --min-age 1d -f python
  pgrep.py --fzf --min-age 1h
  pgrep.py -a -f yt-dlp
  pgrep.py                       # pick PIDs with fzf
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterable

__version__ = "0.1.0"

TIME_UNITS = {
    "ms": 0.001,
    "millisecond": 0.001,
    "s": 1,
    "sec": 1,
    "second": 1,
    "m": 60,
    "min": 60,
    "minute": 60,
    "h": 3600,
    "hr": 3600,
    "hour": 3600,
    "d": 86400,
    "day": 86400,
    "w": 604800,
    "week": 604800,
    "mo": 2592000,
    "mon": 2592000,
    "month": 2592000,
    "y": 31536000,
    "yr": 31536000,
    "year": 31536000,
}


def human_to_seconds(value: str | None) -> int | float | None:
    """Parse an lb duration (bare numbers are minutes)."""
    if value is None:
        return None

    value = value.strip().lower()

    numbers = re.findall(r"\d+\.?\d*", value)
    if not numbers:
        msg = f"No numeric value found in duration: {value!r}"
        raise ValueError(msg)
    number = numbers[0]

    units = re.findall(r"[a-z]+", value, re.IGNORECASE)
    if units:
        unit = units[0]
        if unit not in {"s", "ms"}:
            unit = unit.rstrip("s")
    else:
        unit = "m"

    if unit not in TIME_UNITS:
        msg = f"Unknown time unit {unit!r} in duration: {value!r}"
        raise ValueError(msg)

    seconds = float(number) * TIME_UNITS[unit]
    return int(seconds) if seconds.is_integer() else seconds


def duration_seconds(value: str) -> float:
    seconds = human_to_seconds(value)
    if seconds is None:
        raise ValueError(f"No duration found: {value!r}")
    return float(seconds)


def constraint_matches(age: float, spec: str) -> bool:
    """Apply one `lb -d` style constraint to a process age in seconds."""
    if spec.startswith(">"):
        return age > duration_seconds(spec.removeprefix(">"))
    if spec.startswith("<"):
        return age < duration_seconds(spec.removeprefix("<"))
    if spec.startswith("+"):
        return age >= duration_seconds(spec.removeprefix("+"))
    if spec.startswith("-"):
        return age <= duration_seconds(spec.removeprefix("-"))

    if "%" in spec:
        value_str, percent_str = spec.split("%", 1)
        value = duration_seconds(value_str)
        percent = float(percent_str)
        margin = value * (percent / 100)
        return value - margin <= age <= value + margin

    return age == duration_seconds(spec)


def age_matches(
    age: float | None,
    durations: Iterable[str],
    minimums: Iterable[str],
    maximums: Iterable[str],
) -> bool:
    """Return True when a process age passes every age constraint."""
    if age is None:
        age = 0.0

    for spec in durations:
        if not constraint_matches(age, spec):
            return False

    for spec in minimums:
        minimum = duration_seconds(spec)
        if age < minimum:
            return False

    for spec in maximums:
        maximum = duration_seconds(spec)
        if age > maximum:
            return False

    return True


def read_uptime() -> float:
    with open("/proc/uptime", encoding="ascii") as handle:
        return float(handle.read().split()[0])


def process_age(pid: int, uptime: float | None = None) -> float | None:
    """Return how long a process has been running, in seconds."""
    if uptime is None:
        uptime = read_uptime()

    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            stat = handle.read()
        after_comm = stat[stat.rfind(b")") + 2 :].split()
        start_ticks = int(after_comm[19])
        age = uptime - (start_ticks / os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError, IndexError):
        return None
    return max(0.0, age)


def process_command(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            parts = handle.read().split(b"\0")
        command = " ".join(part.decode(errors="replace") for part in parts if part)
        if command:
            return command
    except OSError:
        pass

    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return "?"


def process_name(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return "?"


def has_signal_handler(pid: int, signo: int) -> bool:
    if signo <= 0:
        return False
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("SigCgt:"):
                    mask = int(line.split()[1], 16)
                    return bool(mask & (1 << (signo - 1)))
    except (OSError, ValueError, IndexError):
        return False
    return False


def signal_number(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        name = value.upper()
        if not name.startswith("SIG"):
            name = f"SIG{name}"
        try:
            number = int(getattr(signal, name))
        except AttributeError:
            match = re.fullmatch(r"SIG(RTMIN|RTMAX)([+-]\d+)?", name)
            if not match:
                raise ValueError(f"unknown signal: {value!r}") from None
            base = signal.SIGRTMIN if match.group(1) == "RTMIN" else signal.SIGRTMAX
            number = int(base) + int(match.group(2) or 0)
    if not 0 <= number < getattr(signal, "NSIG", 65):
        raise ValueError(f"unknown signal: {value!r}")
    return number


def short_signal(value: str) -> str | None:
    """Return the signal part of a `-TERM`/`-9` style argument."""
    if not value.startswith("-") or value in {"-", "--"} or value.startswith("--"):
        return None
    body = value[1:]
    if body.isdigit():
        try:
            signal_number(body)
        except ValueError:
            return None
        return body
    try:
        signal_number(body)
    except ValueError:
        return None
    return body


VALUE_OPTIONS = {
    "-d",
    "--duration",
    "--min-age",
    "--max-age",
    "--started-before",
    "--started-within",
    "-O",
    "--older",
    "-p",
    "--pid",
    "--pids",
    "-P",
    "--parent",
    "--ppid",
    "-g",
    "--pgroup",
    "--pgid",
    "-G",
    "--group",
    "--gid",
    "-s",
    "--session",
    "--sid",
    "-t",
    "--terminal",
    "--tty",
    "-u",
    "--euid",
    "--user",
    "-U",
    "--uid",
    "-F",
    "--pidfile",
    "-r",
    "--runstates",
    "--state",
    "--cgroup",
    "--ns",
    "--nslist",
    "--env",
    "--signal",
    "-q",
    "--queue",
}


def expand_signal_arguments(argv: list[str]) -> list[str]:
    expanded: list[str] = []
    after_double_dash = False
    expecting_value = False
    for arg in argv:
        if after_double_dash:
            expanded.append(arg)
            continue
        if arg == "--":
            after_double_dash = True
            expanded.append(arg)
            continue
        if expecting_value:
            expanded.append(arg)
            expecting_value = False
            continue
        if arg in VALUE_OPTIONS:
            expanded.append(arg)
            expecting_value = True
            continue
        sig = short_signal(arg)
        if sig is not None:
            expanded.extend(["--signal", sig])
        else:
            expanded.append(arg)
    return expanded


def procps_tool(name: str) -> str:
    for directory in ("/usr/bin", "/bin"):
        path = os.path.join(directory, name)
        if os.access(path, os.X_OK):
            return path
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(name)


def fzf_select(pids: list[int]) -> list[int] | None:
    """Pick from pids interactively. Returns None when fzf is unavailable."""
    fzf = shutil.which("fzf")
    if not fzf:
        return None
    if not pids:
        return []

    listing = "".join(f"{pid}\t{process_command(pid)}\n" for pid in pids)
    result = subprocess.run(
        [
            fzf,
            "--multi",
            "--prompt=Processes> ",
            "--header=PID\tCOMMAND",
            "--header-first",
            "--preview",
            (
                "ps -ww -o pid,ppid,user,%cpu,rss,start,args -p {1}"
                " || echo 'Cannot preview {1} because it exited.'"
            ),
            "--preview-window=bottom:4:wrap",
        ],
        input=listing,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []

    selected: list[int] = []
    for line in result.stdout.splitlines():
        try:
            selected.append(int(line.split(maxsplit=1)[0]))
        except (ValueError, IndexError):
            continue
    return selected


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pgrep",
        description=__doc__,
        formatter_class=argparse.RawTextHelpFormatter,
        allow_abbrev=False,
    )

    age = parser.add_argument_group("age filters (lb duration syntax)")
    age.add_argument(
        "-d",
        "--duration",
        action="append",
        default=[],
        metavar="SPEC",
        help="""constrain process age using lb's duration interface
  -d 5m       exactly 5 minutes
  -d-5m      at most 5 minutes
  -d+5m      at least 5 minutes
  -d 5m%%10   5 minutes +/- 10 percent
  -d+1h -d-6h""",
    )
    age.add_argument(
        "--min-age",
        "--started-before",
        action="append",
        default=[],
        metavar="AGE",
        help="minimum age, inclusive (--min-age 1h; bare numbers are minutes)",
    )
    age.add_argument(
        "--max-age",
        "--started-within",
        action="append",
        default=[],
        metavar="AGE",
        help="maximum age, inclusive (--max-age 30m; bare numbers are minutes)",
    )

    selection = parser.add_argument_group("process selection (passed to pgrep)")
    selection.add_argument(
        "-f", "--full", action="store_true", help="match the full command line"
    )
    selection.add_argument("-g", "--pgroup", "--pgid", metavar="PGID,...")
    selection.add_argument(
        "-G", "--group", "--gid", metavar="GID,...", help="real group ID or name"
    )
    selection.add_argument("-i", "--ignore-case", action="store_true")
    selection.add_argument(
        "-n", "--newest", action="store_true", help="select only the newest match"
    )
    selection.add_argument(
        "-o", "--oldest", action="store_true", help="select only the oldest match"
    )
    selection.add_argument(
        "-O",
        "--older",
        metavar="SECONDS",
        help="pgrep's native older-than filter (plain seconds, unlike -d)",
    )
    selection.add_argument(
        "-p",
        "--pid",
        "--pids",
        action="append",
        default=[],
        metavar="PID,...",
    )
    selection.add_argument(
        "-P", "--parent", "--ppid", action="append", default=[], metavar="PPID,..."
    )
    selection.add_argument("-s", "--session", "--sid", metavar="SID,...")
    selection.add_argument("-t", "--terminal", "--tty", metavar="TTY,...")
    selection.add_argument("-u", "--euid", "--user", metavar="UID,...")
    selection.add_argument(
        "-U", "--uid", metavar="UID,...", help="real user ID or name"
    )
    selection.add_argument("-x", "--exact", action="store_true")
    selection.add_argument("-F", "--pidfile", metavar="FILE")
    selection.add_argument("-L", "--logpidfile", action="store_true")
    selection.add_argument("-r", "--runstates", "--state", metavar="STATE,...")
    selection.add_argument("--cgroup", metavar="GROUP,...")
    selection.add_argument("--ns", metavar="PID")
    selection.add_argument("--nslist", metavar="NS,...")
    selection.add_argument("--env", metavar="NAME=VALUE,...")
    selection.add_argument(
        "-A",
        "--ignore-ancestors",
        dest="ignore_ancestors",
        action="store_true",
        default=True,
        help="exclude this process and its ancestors (default)",
    )
    selection.add_argument(
        "--allow-ancestors",
        dest="ignore_ancestors",
        action="store_false",
        help="allow ancestor processes to match (the wrapper itself is still excluded)",
    )

    output = parser.add_argument_group("output and handler filtering")
    output.add_argument(
        "-a", "--list-full", action="store_true", help="print PID and full command line"
    )
    output.add_argument(
        "-l", "--list-name", action="store_true", help="print PID and process name"
    )
    output.add_argument(
        "-c", "--count", action="store_true", help="print a count instead of PIDs"
    )
    output.add_argument(
        "-H",
        "--require-handler",
        action="store_true",
        help="match only processes with a handler for --signal",
    )
    output.add_argument(
        "--signal",
        default="TERM",
        metavar="SIG",
        help="signal used by --require-handler (default: TERM)",
    )
    output.add_argument(
        "--fzf",
        action="store_true",
        help="choose from the filtered PIDs with fzf\n"
        "(default when there is no pattern, no pid, and a terminal)",
    )
    output.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )

    parser.add_argument("patterns", nargs="*", metavar="PATTERN")
    return parser


def comma_join(values: list[str]) -> str | None:
    return ",".join(values) if values else None


def build_pgrep_command(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> list[str]:
    if args.pid and args.pidfile:
        parser.error("--pid and --pidfile conflict")

    command = [procps_tool("pgrep")]
    if args.full:
        command.append("-f")
    if args.ignore_case:
        command.append("-i")
    if args.newest:
        command.append("-n")
    if args.oldest:
        command.append("-o")
    if args.exact:
        command.append("-x")
    if args.logpidfile:
        command.append("-L")
    if args.ignore_ancestors:
        command.append("-A")

    options = {
        "-g": args.pgroup,
        "-G": args.group,
        "-O": args.older,
        "-p": comma_join(args.pid),
        "-P": comma_join(args.parent),
        "-s": args.session,
        "-t": args.terminal,
        "-u": args.euid,
        "-U": args.uid,
        "-F": args.pidfile,
        "-r": args.runstates,
        "--cgroup": args.cgroup,
        "--ns": args.ns,
        "--nslist": args.nslist,
        "--env": args.env,
    }
    for option, value in options.items():
        if value is not None:
            command.extend([option, str(value)])

    command.append("--")
    if not args.patterns and not args.pid and not args.pidfile:
        command.append(".*")
    elif len(args.patterns) == 1:
        command.append(args.patterns[0])
    elif args.patterns:
        command.append("|".join(f"({pattern})" for pattern in args.patterns))
    else:
        command.append(".*")

    return command


def selection_filters_present(args: argparse.Namespace) -> bool:
    return any(
        (
            args.full,
            args.pgroup,
            args.group,
            args.ignore_case,
            args.newest,
            args.oldest,
            args.older,
            args.pid,
            args.parent,
            args.session,
            args.terminal,
            args.euid,
            args.uid,
            args.exact,
            args.pidfile,
            args.logpidfile,
            args.runstates,
            args.cgroup,
            args.ns,
            args.nslist,
            args.env,
            args.require_handler,
            args.patterns,
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(expand_signal_arguments(raw_args))

    try:
        signal_number(args.signal)
        # Validate every age expression before touching any process.
        age_matches(0, args.duration, args.min_age, args.max_age)
    except ValueError as error:
        parser.error(str(error))

    interactive = args.fzf
    if not args.patterns and not selection_filters_present(args):
        if args.count:
            parser.error("provide a pattern, --pid, or --pidfile")
        if interactive or sys.stdin.isatty():
            interactive = True
        else:
            parser.error("provide a pattern, --pid, or --pidfile")

    if interactive and not sys.stdin.isatty():
        parser.error("--fzf requires a terminal")

    pgrep_command = build_pgrep_command(args, parser)
    result = subprocess.run(pgrep_command, capture_output=True, text=True, check=False)
    if result.returncode not in (0, 1):
        if result.stderr:
            sys.stderr.write(result.stderr)
        return result.returncode or 1

    pids: list[int] = []
    seen: set[int] = set()
    for token in result.stdout.split():
        try:
            pid = int(token)
        except ValueError:
            continue
        if pid == os.getpid() or pid in seen:
            continue
        seen.add(pid)
        pids.append(pid)

    need_age = bool(args.duration or args.min_age or args.max_age)
    uptime = read_uptime() if need_age else None
    signo = signal_number(args.signal)

    filtered: list[int] = []
    for pid in pids:
        if need_age:
            age = process_age(pid, uptime)
            if age is None or not age_matches(
                age, args.duration, args.min_age, args.max_age
            ):
                continue
        if args.require_handler and not has_signal_handler(pid, signo):
            continue
        filtered.append(pid)
    pids = filtered

    if interactive:
        selected = fzf_select(pids)
        if selected is None:
            parser.error("fzf is not installed")
        pids = selected

    if args.count:
        print(len(pids))
        return 0 if pids else 1

    if args.list_full:
        for pid in pids:
            print(f"{pid} {process_command(pid)}")
    elif args.list_name:
        for pid in pids:
            print(f"{pid} {process_name(pid)}")
    else:
        for pid in pids:
            print(pid)
    return 0 if pids else 1


if __name__ == "__main__":
    sys.exit(main())
