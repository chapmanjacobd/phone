#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Capture a small, safe snapshot of Android configuration.

Run this on the phone while Shizuku is available:

    python3 android/snapshot.py

Or from another machine that can reach the phone over SSH:

    python3 android/snapshot.py --ssh phone

The snapshot contains the installed-app inventory, default app roles, selected
settings, and the quick-settings layout. Device identifiers, Wi-Fi passwords,
account names, and personal content are not captured. See android/README.md
for the file list and restore workflow.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import logging
import re
import shlex
import subprocess
import sys
from pathlib import Path

from allowlist import SETTINGS

LOGGER = logging.getLogger(__name__)

DEFAULT_OUTPUT = Path(__file__).resolve().parent / "tracked"

SNAPSHOT_SCRIPT = r"""
set +e
work=/data/local/tmp/android-snapshot.$$
mkdir -p "$work" || exit 1

pm list packages -i > "$work/packages_installer" 2>&1
pm list packages -s > "$work/packages_system" 2>&1
pm list packages -d > "$work/packages_disabled" 2>&1
pm list packages -u -s > "$work/packages_system_all" 2>&1
settings list system > "$work/settings_system" 2>&1
settings list secure > "$work/settings_secure" 2>&1
settings list global > "$work/settings_global" 2>&1

{
  for user in $(pm list users 2>/dev/null | sed -n 's/.*UserInfo{\([0-9]*\):.*/\1/p'); do
    for role in \
      android.app.role.ASSISTANT \
      android.app.role.BROWSER \
      android.app.role.CALL_REDIRECTION \
      android.app.role.CALL_SCREENING \
      android.app.role.DIALER \
      android.app.role.EMERGENCY \
      android.app.role.HOME \
      android.app.role.NOTES \
      android.app.role.SMS \
      android.app.role.SYSTEM_WELLBEING \
      android.app.role.WALLET \
      android.app.role.WELLBEING
    do
      for package in $(cmd role get-role-holders --user "$user" "$role" 2>/dev/null); do
        printf '%s\t%s\t%s\n' "$user" "$role" "$package"
      done
    done
  done
} > "$work/roles" 2>&1

wait
{
  printf '\n@@SNAPSHOT PACKAGES_INSTALLER\n'; cat "$work/packages_installer"
  printf '\n@@SNAPSHOT PACKAGES_SYSTEM\n'; cat "$work/packages_system"
  printf '\n@@SNAPSHOT PACKAGES_DISABLED\n'; cat "$work/packages_disabled"
  printf '\n@@SNAPSHOT PACKAGES_SYSTEM_ALL\n'; cat "$work/packages_system_all"
  printf '\n@@SNAPSHOT SETTINGS_SYSTEM\n'; cat "$work/settings_system"
  printf '\n@@SNAPSHOT SETTINGS_SECURE\n'; cat "$work/settings_secure"
  printf '\n@@SNAPSHOT SETTINGS_GLOBAL\n'; cat "$work/settings_global"
  printf '\n@@SNAPSHOT ROLES\n'; cat "$work/roles"
} > "$work/snapshot" 2>&1

out=/sdcard/Download/.android-snapshot.$$
cat "$work/snapshot" > "$out"
chmod 644 "$out" 2>/dev/null
rm -rf "$work"
printf '\n@@PATH %s\n' "$out"
"""

REQUIRED_SECTIONS = (
    "PACKAGES_INSTALLER",
    "PACKAGES_SYSTEM",
    "PACKAGES_DISABLED",
    "PACKAGES_SYSTEM_ALL",
    "SETTINGS_SYSTEM",
    "SETTINGS_SECURE",
    "SETTINGS_GLOBAL",
    "ROLES",
)

SECTION_MARKER = "@@SNAPSHOT "
PATH_MARKER = "@@PATH "
PACKAGE_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+")


class SnapshotError(RuntimeError):
    """Raised when the Android shell did not return a usable snapshot."""


def escape_tsv(value: str) -> str:
    """Escape one TSV field so it stays on one line."""
    return (
        value.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def unescape_tsv(value: str) -> str:
    """Reverse :func:`escape_tsv`."""
    result: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            index += 1
            escaped = value[index]
            result.append(
                {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(
                    escaped, "\\" + escaped
                )
            )
        else:
            result.append(char)
        index += 1
    return "".join(result)


def split_sections(output: str) -> dict[str, str]:
    """Split marked shell output into sections."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in output.splitlines():
        if line.startswith(SECTION_MARKER):
            current = line[len(SECTION_MARKER) :].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip("\n") for name, lines in sections.items()}


def parse_package_names(text: str) -> set[str]:
    """Return package names from plain ``pm list packages`` output."""
    return {
        line[len("package:") :].strip()
        for line in text.splitlines()
        if line.startswith("package:")
    }


def parse_installers(text: str) -> dict[str, str]:
    """Return package to installer mappings from ``pm list packages -i``."""
    installers: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(
            r"^package:(?P<name>\S+)\s+installer=(?P<installer>\S+)\s*$",
            line,
        )
        if match:
            installers[match.group("name")] = match.group("installer")
    return installers


def app_file_name(installer: str) -> str:
    """Return the flat package-list filename for one installer."""
    if installer in ("", "null") or not PACKAGE_PATTERN.fullmatch(installer):
        return "apps-unknown.txt"
    return f"apps-{installer}.txt"


def package_lines(packages: set[str]) -> str:
    """Return sorted package names, one per line."""
    return "".join(f"{package}\n" for package in sorted(packages))


def build_app_files(
    installer_packages: str,
    system_packages: str,
    disabled_packages: str,
    system_all: str,
) -> dict[str, str]:
    """Split non-system packages by installer and collect disabled ones."""
    installers = parse_installers(installer_packages)
    system = parse_package_names(system_packages)
    disabled = parse_package_names(disabled_packages)
    removed = parse_package_names(system_all) - system

    files = {
        "apps-system.txt": package_lines(system - disabled),
        "apps-disabled.txt": package_lines(disabled),
        "apps-system-uninstalled.txt": package_lines(removed),
    }
    groups: dict[str, set[str]] = {}
    for package, installer in installers.items():
        if package in system or package in disabled:
            continue
        groups.setdefault(app_file_name(installer), set()).add(package)
    for name, packages in groups.items():
        files[name] = package_lines(packages)
    return files


def settings_values(text: str) -> dict[str, str]:
    """Return raw ``settings list`` output as a mapping."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key] = value
    return values


def parse_settings(text: str, allowlist: set[str] | frozenset[str]) -> str:
    """Keep allowlisted keys and write sorted ``key<TAB>value`` rows."""
    values = settings_values(text)
    return "".join(
        f"{escape_tsv(key)}\t{escape_tsv(values[key])}\n"
        for key in sorted(values)
        if key in allowlist
    )


def parse_quick_settings_tiles(value: str) -> str:
    """Return quick-settings tiles in their configured order."""
    if value in ("", "null"):
        return ""
    tiles: list[str] = []
    for tile in value.split(","):
        tile = tile.strip()
        if tile and tile not in tiles:
            tiles.append(tile)
    return "".join(f"{tile}\n" for tile in tiles)


def parse_roles(text: str) -> str:
    """Return non-empty role holders as ``user<TAB>role<TAB>package``."""
    rows: set[tuple[int, str, str]] = set()
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        user, role, package = (part.strip() for part in parts)
        if not user.isdigit() or not role or not package:
            continue
        rows.add((int(user), role, package))
    return "".join(
        f"{user}\t{role}\t{package}\n"
        for user, role, package in sorted(rows)
    )


def capture(output: str) -> dict[str, str]:
    """Turn marked shell output into the tracked snapshot files."""
    sections = split_sections(output)
    missing = [name for name in REQUIRED_SECTIONS if name not in sections]
    if missing:
        raise SnapshotError(
            "missing sections: "
            + ", ".join(missing)
            + " (is Shizuku running and rish usable?)"
        )

    secure = settings_values(sections["SETTINGS_SECURE"])
    files = build_app_files(
        sections["PACKAGES_INSTALLER"],
        sections["PACKAGES_SYSTEM"],
        sections["PACKAGES_DISABLED"],
        sections["PACKAGES_SYSTEM_ALL"],
    )
    files.update(
        {
            "settings-system.tsv": parse_settings(
                sections["SETTINGS_SYSTEM"], set(SETTINGS["system"])
            ),
            "settings-secure.tsv": parse_settings(
                sections["SETTINGS_SECURE"], set(SETTINGS["secure"])
            ),
            "settings-global.tsv": parse_settings(
                sections["SETTINGS_GLOBAL"], set(SETTINGS["global"])
            ),
            "roles.tsv": parse_roles(sections["ROLES"]),
            "quick-settings-tiles.txt": parse_quick_settings_tiles(
                secure.get("sysui_qs_tiles", "")
            ),
        }
    )
    return files


def run_remote(
    script: str,
    *,
    ssh_host: str | None = None,
    rish: str = "rish",
    timeout: float = 180.0,
) -> subprocess.CompletedProcess[str]:
    """Run *script* as one ``sh`` process through rish.

    rish forwards output from each process it spawns, and a long multi-command
    script can arrive out of order. Running the script through ``sh`` from a
    single pipeline keeps shell redirections and command ordering intact.
    """
    encoded = base64.b64encode(script.encode("utf-8")).decode("ascii")
    command = f"echo {encoded} | base64 -d | sh"
    if ssh_host:
        argv = [
            "ssh",
            ssh_host,
            f"{shlex.quote(rish)} -c {shlex.quote(command)}",
        ]
    else:
        argv = [rish, "-c", command]
    try:
        return subprocess.run(
            argv,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SnapshotError(f"{' '.join(argv)}: {error}") from error


def capture_remote(
    *,
    ssh_host: str | None = None,
    rish: str = "rish",
    timeout: float = 180.0,
) -> str:
    """Run the snapshot script and return its data file.

    The data is written to shared storage and fetched with a plain SSH read
    instead of being streamed through rish, which can reorder large output.
    """
    result = run_remote(
        SNAPSHOT_SCRIPT, ssh_host=ssh_host, rish=rish, timeout=timeout
    )
    output = (result.stdout or "") + (result.stderr or "")
    LOGGER.debug("snapshot status output:\n%s", output)
    match = re.search(
        rf"^{re.escape(PATH_MARKER)}(.+)$", output, re.MULTILINE
    )
    if match is None:
        raise SnapshotError(
            "snapshot script did not report a data path: " + output[-1000:]
        )
    path = match.group(1).strip()

    try:
        if ssh_host:
            fetch = subprocess.run(
                ["ssh", ssh_host, f"cat {shlex.quote(path)}"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
            if fetch.returncode != 0:
                raise SnapshotError(
                    f"could not read {path}: {(fetch.stdout or '').strip()}"
                )
            data = fetch.stdout or ""
        else:
            data = Path(path).read_text(encoding="utf-8")
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SnapshotError(f"could not read {path}: {error}") from error
    finally:
        try:
            if ssh_host:
                subprocess.run(
                    ["ssh", ssh_host, f"rm -f {shlex.quote(path)}"],
                    text=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=timeout,
                    check=False,
                )
            else:
                Path(path).unlink(missing_ok=True)
        except (OSError, subprocess.TimeoutExpired):
            LOGGER.warning("could not remove %s", path)

    if not data.strip():
        raise SnapshotError("snapshot data file is empty")
    return data


def write_snapshot(files: dict[str, str], output: Path) -> None:
    """Write every snapshot file with a trailing newline."""
    output.mkdir(parents=True, exist_ok=True)
    for name in sorted(files):
        content = files[name]
        if content and not content.endswith("\n"):
            content += "\n"
        (output / name).write_text(content, encoding="utf-8")
    print(f"wrote {len(files)} files to {output}")


def diff_snapshot(files: dict[str, str], output: Path) -> list[str]:
    """Return unified diffs between *files* and *output*."""
    diffs: list[str] = []
    for name in sorted(files):
        path = output / name
        previous = path.read_text(encoding="utf-8") if path.exists() else ""
        current = files[name]
        if previous == current:
            continue
        diffs.append(
            "".join(
                difflib.unified_diff(
                    previous.splitlines(keepends=True),
                    current.splitlines(keepends=True),
                    fromfile=f"a/{name}",
                    tofile=f"b/{name}",
                )
            )
        )
    return diffs


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="snapshot directory (default: %(default)s)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the device with the tracked snapshot without writing",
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
        help="log shell output (repeat for more detail)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Capture or check the tracked snapshot."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
    )

    try:
        files = capture(
            capture_remote(
                ssh_host=args.ssh,
                rish=args.rish,
                timeout=args.timeout,
            )
        )
    except SnapshotError as error:
        print(f"snapshot: {error}", file=sys.stderr)
        return 1

    if args.check:
        diffs = diff_snapshot(files, args.output)
        if diffs:
            sys.stdout.writelines(diffs)
            return 1
        print("no changes")
        return 0

    write_snapshot(files, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
