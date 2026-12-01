#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Keep Tailscale and the tailnet-only sshd reachable.

The phone's sshd listens only on the Tailscale address (see
``sshd_config.d/99-lockdown.conf``). When Tailscale stops, that address
disappears and sshd can be left holding a dead listener. Reconnecting Tailscale
does not always make sshd recover, so the fix is to kill the listener and let
runsv start it again.

This helper checks both pieces in one pass. It is meant to run from a Tasker
profile every few minutes. When the tailnet address is missing it sends
Tailscale's exported ``CONNECT_VPN`` broadcast; when the address is present but
port 8022 refuses connections it runs ``pkill -x sshd``. The exact process name
matters: killing ``sshd-session`` too would drop working sessions.

It prints one or more Tasker-friendly lines::

    ok|tailscale up|sshd listening
    reconnect|tailscale|com.tailscale.ipn.CONNECT_VPN
    restart|sshd|100.64.0.1:8022
    error|sshd|sshd did not listen on 100.64.0.1:8022 within 20s

``--dry-run`` reports what it would do without connecting or restarting.

Examples
--------
>>> tailnet_up("100.64.0.1", "inet 100.64.0.1  netmask 255.255.255.255")
True
>>> tailnet_up("100.64.0.1", "inet 127.0.0.1  netmask 255.0.0.0")
False
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from tasker_common import configure_logging

LOGGER = logging.getLogger("tailnet_watchdog")

TAILNET_IP_FILE = Path(__file__).with_name("tailnet-ip")
DEFAULT_PORT = 8022
DEFAULT_WAIT = 20.0
DEFAULT_PROBE_TIMEOUT = 2.0
CONNECT_ACTION = "com.tailscale.ipn.CONNECT_VPN"
CONNECT_COMPONENT = "com.tailscale.ipn/com.tailscale.ipn.IPNReceiver"


def default_tailnet_ip() -> str:
    """Return the tracked tailnet address, with an optional env override."""
    override = os.environ.get("TAILNET_IP", "").strip()
    if override:
        return _valid_address(override, "TAILNET_IP")
    try:
        value = TAILNET_IP_FILE.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise SystemExit(f"cannot read {TAILNET_IP_FILE}: {error}") from error
    if not value:
        raise SystemExit(f"{TAILNET_IP_FILE} is empty")
    return _valid_address(value, str(TAILNET_IP_FILE))


def _valid_address(value: str, source: str) -> str:
    """Return *value* when it is an IPv4 or IPv6 address."""
    try:
        ipaddress.ip_address(value)
    except ValueError as error:
        raise SystemExit(f"{source} is not an IP address: {value!r}") from error
    return value


def _binary(name: str, fallback: str) -> str:
    """Return *name* from PATH, or *fallback* when it is not installed."""
    return shutil.which(name) or fallback


def ifconfig_text() -> str:
    """Return the current ``ifconfig`` output."""
    try:
        result = subprocess.run(
            [_binary("ifconfig", "/data/data/com.termux/files/usr/bin/ifconfig")],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        LOGGER.warning("ifconfig failed: %s", error)
        return ""
    return result.stdout


def tailnet_up(ip: str, text: str) -> bool:
    """Return whether *ip* is present in an interface listing.

    Examples
    --------
    >>> tailnet_up("100.64.0.1", "inet 100.64.0.1 netmask 255.255.255.255")
    True
    >>> tailnet_up("fd7a:115c:a1e0::1", "inet6 fd7a:115c:a1e0::1 prefixlen 64")
    True
    """
    if ":" in ip:
        pattern = re.compile(rf"(?<![0-9A-Fa-f:]){re.escape(ip)}(?![0-9A-Fa-f:])")
        return any(
            "inet6 " in line and pattern.search(line) for line in text.splitlines()
        )
    pattern = re.compile(rf"(?<![\d.]){re.escape(ip)}(?![\d.])")
    return any(
        "inet " in line and pattern.search(line) for line in text.splitlines()
    )


def port_open(host: str, port: int, timeout: float = DEFAULT_PROBE_TIMEOUT) -> bool:
    """Return whether a TCP connection to *host*:*port* succeeds."""
    try:
        connection = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return False
    connection.close()
    return True


def connect_tailscale() -> tuple[bool, str]:
    """Ask Tailscale's exported receiver to bring the VPN up."""
    command = [
        _binary("am", "/system/bin/am"),
        "broadcast",
        "-a",
        CONNECT_ACTION,
        "-n",
        CONNECT_COMPONENT,
    ]
    LOGGER.debug("running %s", " ".join(command))
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    output = result.stdout.strip()
    if result.returncode != 0:
        return False, output or f"am broadcast exited {result.returncode}"
    return True, output


def wait_for_tailnet(ip: str, wait: float) -> bool:
    """Wait until *ip* appears in ``ifconfig``, or *wait* seconds elapse."""
    deadline = time.monotonic() + wait
    while True:
        if tailnet_up(ip, ifconfig_text()):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def wait_for_port(host: str, port: int, wait: float) -> bool:
    """Wait until *host*:*port* accepts connections, or *wait* seconds elapse."""
    deadline = time.monotonic() + wait
    while True:
        if port_open(host, port):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def android_shell_available() -> bool:
    """Return whether this is Android, where killing sshd is intentional.

    The helper is meant to run from Termux. On a regular Linux host, an
    executable named ``sshd`` is likely the system daemon and must not be
    killed by a phone watchdog.
    """
    return bool(os.environ.get("ANDROID_ROOT")) or Path("/system/bin/am").is_file()


def restart_sshd(host: str, port: int, wait: float) -> tuple[bool, str]:
    """Kill the sshd listener and wait for runsv to start a new one."""
    if not android_shell_available():
        return False, "refusing to kill sshd outside Android"
    pids = sshd_pids()
    for pid in pids:
        LOGGER.debug("stopping sshd pid %d", pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        except OSError as error:
            return False, f"could not stop sshd pid {pid}: {error}"

    if wait_for_port(host, port, wait):
        return True, ""
    return False, f"sshd did not listen on {host}:{port} within {wait:g}s"


def sshd_pids(proc: Path = Path("/proc")) -> list[int]:
    """Return the PIDs whose executable is named ``sshd``.

    The tailnet sessions run as ``sshd-session``, so matching the executable
    name rather than a substring leaves active sessions alone.

    Examples
    --------
    >>> from tempfile import TemporaryDirectory
    >>> with TemporaryDirectory() as directory:
    ...     root = Path(directory)
    ...     _ = (root / "42").mkdir()
    ...     _ = (root / "42" / "cmdline").write_bytes(b"/usr/bin/sshd\\0-D\\0")
    ...     _ = (root / "43").mkdir()
    ...     _ = (root / "43" / "cmdline").write_bytes(b"/usr/libexec/sshd-session\\0")
    ...     sshd_pids(root)
    [42]
    """
    pids: list[int] = []
    try:
        entries = list(proc.iterdir())
    except OSError:
        return pids
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if arguments and Path(os.fsdecode(arguments[0])).name == "sshd":
            pids.append(int(entry.name))
    return pids


def cmd_check(args: argparse.Namespace) -> int:
    """Run one watchdog pass."""
    events: list[str] = []
    up = tailnet_up(args.tailnet_ip, ifconfig_text())

    if not up:
        if args.dry_run:
            events.append(f"would-reconnect|tailscale|{CONNECT_ACTION}")
        else:
            ok, message = connect_tailscale()
            if not ok:
                events.append(f"error|tailscale|{message}")
            elif wait_for_tailnet(args.tailnet_ip, args.wait):
                events.append(f"reconnect|tailscale|{CONNECT_ACTION}")
            else:
                events.append(
                    f"error|tailscale|{args.tailnet_ip} did not appear "
                    f"within {args.wait:g}s"
                )
        if args.dry_run or events[0].startswith("error|"):
            print("\n".join(events))
            return 1 if events[0].startswith("error|") else 0

    if port_open(args.tailnet_ip, args.port, args.probe_timeout):
        if not events:
            events.append("ok|tailscale up|sshd listening")
    elif args.dry_run:
        events.append(f"would-restart|sshd|{args.tailnet_ip}:{args.port}")
    else:
        ok, message = restart_sshd(args.tailnet_ip, args.port, args.wait)
        if ok:
            events.append(f"restart|sshd|{args.tailnet_ip}:{args.port}")
        else:
            events.append(f"error|sshd|{message}")

    print("\n".join(events))
    return 1 if any(event.startswith("error|") for event in events) else 0


def address_argument(value: str) -> str:
    """Return an IPv4 or IPv6 address for argparse."""
    try:
        ipaddress.ip_address(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not an IP address: {value!r}") from error
    return value


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Reconnect Tailscale and restart its sshd listener."
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="run one watchdog pass")
    check.add_argument(
        "--tailnet-ip",
        type=address_argument,
        default=default_tailnet_ip(),
    )
    check.add_argument("--port", type=int, default=DEFAULT_PORT)
    check.add_argument(
        "--wait",
        type=float,
        default=DEFAULT_WAIT,
        help="seconds to wait after a reconnect or restart (default: %(default)s)",
    )
    check.add_argument(
        "--probe-timeout",
        type=float,
        default=DEFAULT_PROBE_TIMEOUT,
        help="TCP connect timeout in seconds (default: %(default)s)",
    )
    check.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would change without connecting or restarting",
    )
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
