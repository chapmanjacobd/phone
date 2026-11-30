#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Restore a full Tasker backup through Tasker's Restore screen.

Tasker's project import refuses to replace tasks that already exist, so
updating an existing setup needs a full backup restore. Tasker only exposes
that from its Data > Restore screen. This script drives that screen with
``rish`` (the Shizuku shell) and uiautomator dumps.

Run it on the phone:

    python3 tasker/restore.py
    python3 tasker/restore.py path/to/backup.xml

With no backup argument it renders ``tasker/tasker.xml`` with ``secrets.json``
and restores the result. The backup is copied to
``/storage/emulated/0/tasker-restore.xml`` before the file picker is opened.
"""

from __future__ import annotations

import argparse
import logging
import re
import shlex
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

TASKER_DIR = Path(__file__).resolve().parent
TRACKED = TASKER_DIR / "tasker.xml"
DEFAULT_BACKUP = Path("/storage/emulated/0/tasker-restore.xml")
DRY_RUN_BACKUP = Path.home() / ".local/state/tasker/tasker-restore-dry-run.xml"
UI_DUMP = Path("/sdcard/window.xml")
TASKER_PACKAGE = "net.dinglisch.android.taskerm"
TASKER_MAIN = f"{TASKER_PACKAGE}/net.dinglisch.android.taskerm.Tasker"
BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class UiNode:
    """One node from a uiautomator hierarchy dump."""

    text: str
    desc: str
    resource_id: str
    bounds: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        """Return the center point of the node.

        >>> UiNode("", "", "", (10, 20, 30, 60)).center
        (20, 40)
        """
        left, top, right, bottom = self.bounds
        return ((left + right) // 2, (top + bottom) // 2)


def parse_bounds(value: str) -> tuple[int, int, int, int]:
    """Parse a uiautomator bounds string.

    >>> parse_bounds("[0,0][100,50]")
    (0, 0, 100, 50)
    """
    match = BOUNDS_RE.fullmatch(value)
    if match is None:
        raise ValueError(f"invalid bounds: {value!r}")
    left, top, right, bottom = map(int, match.groups())
    return left, top, right, bottom


def load_nodes(path: Path) -> list[UiNode]:
    """Load clickable and visible nodes from a uiautomator dump."""
    root = ET.parse(path).getroot()
    nodes = []
    for element in root.iter("node"):
        bounds_text = element.get("bounds")
        if not bounds_text:
            continue
        try:
            bounds = parse_bounds(bounds_text)
        except ValueError:
            continue
        nodes.append(
            UiNode(
                text=element.get("text") or "",
                desc=element.get("content-desc") or "",
                resource_id=element.get("resource-id") or "",
                bounds=bounds,
            )
        )
    return nodes


def find_node(
    nodes: list[UiNode],
    *,
    text: str | None = None,
    desc: str | None = None,
    resource_id_suffix: str | None = None,
    contains: bool = False,
) -> UiNode | None:
    """Return the first node matching all supplied criteria.

    Parameters
    ----------
    nodes
        Nodes from :func:`load_nodes`.
    text
        Exact text to match, or a substring when *contains* is true.
    desc
        Exact content description to match, or a substring when *contains*
        is true.
    resource_id_suffix
        Match nodes whose resource id ends with this value.
    contains
        Match substrings instead of whole strings.

    Returns
    -------
    UiNode | None
        The first matching node, if any.
    """
    for node in nodes:
        if text is not None:
            candidate = node.text
            if contains:
                if text.lower() not in candidate.lower():
                    continue
            elif candidate != text:
                continue
        if desc is not None:
            candidate = node.desc
            if contains:
                if desc.lower() not in candidate.lower():
                    continue
            elif candidate != desc:
                continue
        if resource_id_suffix is not None and not node.resource_id.endswith(
            resource_id_suffix
        ):
            continue
        return node
    return None


def describe_nodes(nodes: list[UiNode]) -> str:
    """Render a readable summary of the current screen for error messages."""
    lines = []
    for node in nodes:
        if not node.text and not node.desc:
            continue
        lines.append(
            f"  text={node.text!r} desc={node.desc!r} id={node.resource_id!r}"
        )
    return "\n".join(lines) or "  <no labelled nodes>"


def prepare_backup(
    source: Path | None,
    destination: Path = DEFAULT_BACKUP,
) -> Path:
    """Render or copy a full backup and return its canonical path.

    Parameters
    ----------
    source
        Existing full backup, or ``None`` to render the tracked config.
    destination
        Path that Tasker will read in its file picker.

    Returns
    -------
    Path
        The path written to *destination*.
    """
    if source is None:
        LOGGER.info("Rendering %s", TRACKED)
        result = subprocess.run(
            [
                sys.executable,
                str(TASKER_DIR / "tasker.py"),
                "render",
                str(TRACKED),
                "-o",
                str(destination),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise SystemExit(
                f"could not render {TRACKED}:\n{result.stderr.strip()}"
            )
        text = destination.read_text(encoding="utf-8")
    else:
        LOGGER.info("Reading %s", source)
        text = source.read_text(encoding="utf-8")

    if "{{" in text:
        raise SystemExit(
            f"{source or TRACKED} still contains secret tokens; render it first"
        )
    if "<TaskerData" not in text:
        raise SystemExit(f"{source or TRACKED} is not a full Tasker data backup")

    if source is not None and source.resolve() != destination.resolve():
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
    destination.chmod(0o600)
    return destination


class TaskerRestorer:
    """Drive Tasker's full-backup restore screen through rish."""

    def __init__(self, *, rish: str = "rish", timeout: float = 30.0) -> None:
        self.rish_bin = rish
        self.timeout = timeout
        self.nodes: list[UiNode] = []
        self.previous_stay_on: str | None = None

    def rish(
        self, command: str, *, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        """Run a command as the Android shell user."""
        LOGGER.debug("rish: %s", command)
        result = subprocess.run(
            [self.rish_bin, "-c", command],
            check=False,
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if check and result.returncode != 0:
            raise SystemExit(
                f"rish failed ({result.returncode}): {command}\n"
                f"{result.stderr.strip()}"
            )
        return result

    def stay_on(self) -> str | None:
        """Return the current ``stay_on_while_plugged_in`` value."""
        result = self.rish(
            "settings get global stay_on_while_plugged_in", check=False
        )
        value = (result.stdout + result.stderr).strip()
        return value if value.isdigit() else None

    def set_stay_awake(self, enabled: bool) -> None:
        """Keep the screen on while the script runs, then restore the setting."""
        if enabled:
            self.previous_stay_on = self.stay_on()
            LOGGER.info("Keeping the screen on while plugged in")
            self.rish("svc power stayon true", check=False)
            return
        if self.previous_stay_on is not None:
            self.rish(
                "settings put global stay_on_while_plugged_in "
                f"{self.previous_stay_on}",
                check=False,
            )
        else:
            self.rish("svc power stayon false", check=False)

    def dump_after(self, command: str) -> list[UiNode]:
        """Run *command* and return the first UI dump after it."""
        try:
            UI_DUMP.unlink(missing_ok=True)
        except OSError:
            pass
        self.rish(f"{command}; uiautomator dump {UI_DUMP}", check=False)
        if not UI_DUMP.is_file():
            raise SystemExit(f"uiautomator did not write {UI_DUMP}")
        self.nodes = load_nodes(UI_DUMP)
        return self.nodes

    def dump(self) -> list[UiNode]:
        """Return the current screen hierarchy."""
        return self.dump_after("true")

    def wait_for(
        self,
        *,
        text: str | None = None,
        desc: str | None = None,
        resource_id_suffix: str | None = None,
        contains: bool = False,
        timeout: float | None = None,
    ) -> UiNode:
        """Wait for a matching node and return it."""
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        nodes: list[UiNode] = []
        while time.monotonic() < deadline:
            nodes = self.dump()
            node = find_node(
                nodes,
                text=text,
                desc=desc,
                resource_id_suffix=resource_id_suffix,
                contains=contains,
            )
            if node is not None:
                return node
            time.sleep(0.2)
        wanted = text or desc or resource_id_suffix or "<node>"
        raise SystemExit(
            f"timed out waiting for {wanted!r}; current screen:\n"
            f"{describe_nodes(nodes)}"
        )

    def tap(self, node: UiNode, *, dump: bool = True) -> list[UiNode]:
        """Tap the center of *node* and return the resulting UI dump."""
        x, y = node.center
        LOGGER.debug("tap %s at (%d, %d)", node.text or node.desc, x, y)
        if not dump:
            self.rish(f"input tap {x} {y}")
            return self.nodes
        return self.dump_after(f"input tap {x} {y}")

    def ensure_main(self) -> None:
        """Bring Tasker to its main screen."""
        LOGGER.info("Opening Tasker")
        self.dump_after(f"am start -n {TASKER_MAIN}")
        if find_node(self.nodes, text="PROFILES") is not None:
            return
        for _ in range(6):
            self.dump_after("input keyevent 4")
            if find_node(self.nodes, text="PROFILES") is not None:
                return
        LOGGER.info("Restarting Tasker")
        self.dump_after(f"am force-stop {TASKER_PACKAGE}; am start -n {TASKER_MAIN}")
        self.wait_for(text="PROFILES")

    def open_menu(self) -> UiNode:
        """Open Tasker's overflow menu and return the Data item."""
        for _ in range(3):
            more = find_node(self.nodes, desc="More options")
            if more is None:
                more = self.wait_for(desc="More options", timeout=5)
            nodes = self.tap(more)
            data = find_node(nodes, text="Data")
            if data is not None:
                return data
            LOGGER.debug("Tasker menu did not open; retrying")
        raise SystemExit("could not open Tasker's menu")

    def tap_and_type(self, field: UiNode, path: Path) -> None:
        """Focus the file field, replace its text, and submit it."""
        x, y = field.center
        clear = " ".join(["67"] * (len(field.text) + 10))
        command = (
            f"input tap {x} {y}; "
            "sleep 0.2; "
            "input keyevent 123; "
            f"input keyevent {clear}; "
            f"input text {shlex.quote(str(path))}; "
            "input keyevent 66"
        )
        self.dump_after(command)

    def finish_restore(self) -> None:
        """Confirm any restore dialogs and apply the new configuration."""
        deadline = time.monotonic() + self.timeout
        nodes = self.dump()
        while time.monotonic() < deadline:
            error = next(
                (
                    node
                    for node in nodes
                    if node.text
                    and any(
                        word in node.text.lower() for word in ("error", "failed")
                    )
                ),
                None,
            )
            if error is not None:
                raise SystemExit(
                    f"Tasker reported {error.text!r}; current screen:\n"
                    f"{describe_nodes(nodes)}"
                )
            if find_node(nodes, text="PROFILES") is not None:
                break
            button = next(
                (
                    find_node(nodes, text=label)
                    for label in ("YES", "OK", "ALLOW")
                    if find_node(nodes, text=label) is not None
                ),
                None,
            )
            if button is None:
                time.sleep(0.2)
                nodes = self.dump()
                continue
            LOGGER.debug("confirming with %s", button.text)
            nodes = self.tap(button)
        else:
            raise SystemExit(
                "timed out waiting for Tasker to finish restoring; current screen:\n"
                f"{describe_nodes(nodes)}"
            )

        save = find_node(nodes, desc="Save & Apply") or find_node(
            nodes, text="Save & Apply"
        )
        if save is not None:
            LOGGER.info("Applying restored configuration")
            nodes = self.tap(save)
            if find_node(nodes, text="PROFILES") is None:
                self.wait_for(text="PROFILES")

    def restore(self, backup: Path) -> None:
        """Restore *backup* through Tasker's UI."""
        self.ensure_main()
        LOGGER.info("Opening Data > Restore")
        data = self.open_menu()
        nodes = self.tap(data)
        restore_item = find_node(nodes, text="Restore")
        if restore_item is None:
            restore_item = self.wait_for(text="Restore")
        nodes = self.tap(restore_item)
        local = find_node(nodes, text="User Local Backup")
        if local is None:
            local = self.wait_for(text="User Local Backup")
        nodes = self.tap(local)
        field = find_node(nodes, resource_id_suffix="edittext")
        if field is None:
            field = self.wait_for(resource_id_suffix="edittext")
        LOGGER.info("Selecting %s", backup)
        self.tap_and_type(field, backup)
        if (
            find_node(
                self.nodes,
                text="This will overwrite existing data.",
                contains=True,
            )
            is None
        ):
            self.wait_for(text="This will overwrite existing data.", contains=True)
        ok = find_node(self.nodes, text="OK")
        if ok is None:
            ok = self.wait_for(text="OK", timeout=5)
        self.tap(ok, dump=False)
        self.finish_restore()


def check_rish(rish: str) -> None:
    """Verify that rish and the Android shell are available."""
    if shutil.which(rish) is None:
        raise SystemExit(
            f"{rish!r} is not in PATH; run this on the phone with Shizuku running"
        )
    result = subprocess.run(
        [rish, "-c", f"id; pm list packages {TASKER_PACKAGE}"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    output = result.stdout + result.stderr
    if "uid=" not in output:
        raise SystemExit(f"{rish} is not usable: {output.strip()}")
    if f"package:{TASKER_PACKAGE}" not in output:
        raise SystemExit(f"{TASKER_PACKAGE} is not installed")


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "backup",
        nargs="?",
        type=Path,
        help="full backup to restore (default: render tasker/tasker.xml)",
    )
    parser.add_argument(
        "--rish",
        default="rish",
        help="rish executable to use (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="seconds to wait for each UI step (default: %(default)s)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="prepare the backup and print its path without changing Tasker",
    )
    parser.add_argument(
        "--keep-backup",
        action="store_true",
        help="leave the copied restore file on shared storage",
    )
    parser.add_argument(
        "--no-stay-awake",
        action="store_true",
        help="do not set svc power stayon true while restoring",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="log rish commands and UI taps",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the restore workflow."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    source = args.backup.expanduser().resolve() if args.backup else None
    if source is not None and not source.is_file():
        raise SystemExit(f"{source} does not exist")
    if not args.dry_run:
        check_rish(args.rish)
    destination = DRY_RUN_BACKUP if args.dry_run else DEFAULT_BACKUP
    backup = prepare_backup(source, destination)
    if args.dry_run:
        print(backup)
        return 0

    copied = source is None or source.resolve() != backup.resolve()
    restorer = TaskerRestorer(rish=args.rish, timeout=args.timeout)
    if not args.no_stay_awake:
        restorer.set_stay_awake(True)
    try:
        restorer.restore(backup)
    finally:
        if not args.no_stay_awake:
            restorer.set_stay_awake(False)
        if copied and not args.keep_backup:
            backup.unlink(missing_ok=True)
            LOGGER.info("Removed %s", backup)
    LOGGER.info("Restored %s", backup)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
