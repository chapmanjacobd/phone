#!/usr/bin/env python3
"""Show Syncthing device, folder and recent-change status.

Uses the Syncthing REST API directly, so curl and jq are not required.
Set SYNCTHING_API_KEY, or let the script read the key from the Syncthing
config.xml. SYNCTHING_ADDRESS defaults to localhost:8384.

    syncthing.status.py        # summary
    syncthing.status.py -v     # also show IDs and the recent log
"""
from __future__ import annotations

import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from typing import Any

RECENT_CHANGES_LIMIT = 5
LOG_ENTRIES_LIMIT = 15
LOG_MAX_AGE = 300

KEY_RE = re.compile(r"<apikey>([^<]+)</apikey>")

COLOR_PURPLE = "\033[95m"
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[92m"
COLOR_BLUE = "\033[34m"
COLOR_RED = "\033[31m"
COLOR_RESET = "\033[0m"


def init_colors() -> None:
    global COLOR_PURPLE, COLOR_GRAY, COLOR_GREEN, COLOR_BLUE, COLOR_RED, COLOR_RESET
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        COLOR_PURPLE = COLOR_GRAY = COLOR_GREEN = COLOR_BLUE = COLOR_RED = ""
        COLOR_RESET = ""


class ApiError(Exception):
    pass


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def default_config_file() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Syncthing/config.xml"
    config = Path.home() / ".config/syncthing/config.xml"
    if not config.is_file():
        config = Path.home() / ".local/state/syncthing/config.xml"
    return config


def read_api_key() -> str:
    key = os.environ.get("SYNCTHING_API_KEY", "")
    if key:
        return key
    config_file = Path(
        os.environ.get("SYNCTHING_CONFIG_FILE", str(default_config_file()))
    )
    try:
        text = config_file.read_text(errors="replace")
    except OSError:
        return ""
    match = KEY_RE.search(text)
    return match.group(1) if match else ""


class Api:
    def __init__(self, address: str, key: str) -> None:
        if address.startswith(("http://", "https://")):
            self.base = address.rstrip("/")
        else:
            self.base = f"http://{address}"
        self.key = key
        self.cache: dict[str, Any] = {}
        self.context = ssl.create_default_context()
        self.context.check_hostname = False
        self.context.verify_mode = ssl.CERT_NONE

    def get_json(self, path: str) -> Any:
        if path in self.cache:
            return self.cache[path]
        url = f"{self.base}/rest/{path}"
        if os.environ.get("DEBUG"):
            eprint(f"{COLOR_GRAY}CALLING API: {path}{COLOR_RESET}")
        request = urllib.request.Request(url, headers={"X-API-Key": self.key})
        try:
            with urllib.request.urlopen(request, context=self.context, timeout=30) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise ApiError(body or f"HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ApiError(str(exc)) from exc

        if body.strip() == "CSRF Error":
            raise ApiError(body)
        try:
            value = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ApiError(body or str(exc)) from exc
        self.cache[path] = value
        return value


def format_time(value: str) -> str:
    return f"{COLOR_GRAY}{value.partition('.')[0]}{COLOR_RESET}"


def time_to_epoch(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def human_bytes_iec(value: int) -> str:
    """Format like numfmt --to=iec-i --suffix=B (away-from-zero rounding)."""
    if value < 1024:
        return f"{value}B"
    units = ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB")
    size = float(value)
    unit = units[0]
    for unit in units:
        size /= 1024
        if size < 1024 or unit == units[-1]:
            break
    if size < 10:
        return f"{ceil(size * 10) / 10:.1f}{unit}"
    return f"{ceil(size):.0f}{unit}"


def get_messages(api: Api, path: str, field: str, color: str,
                 max_age: int = 0) -> str:
    data = api.get_json(path)
    messages = data.get(field, []) if isinstance(data, dict) else []
    lines = [
        f"{message.get('when', '')} {message.get('message', '')}"
        for message in messages
    ][-LOG_ENTRIES_LIMIT:]

    min_timestamp = datetime.now(UTC).timestamp() - max_age
    result = ""
    last_line = ""
    for line in lines:
        when, _, message = line.partition(" ")
        timestamp = time_to_epoch(when)
        last_line = f"{format_time(when)} {color}{message}{COLOR_RESET}\n"
        if max_age > 0 and timestamp < min_timestamp:
            continue
        result += last_line
    if not result:
        result = last_line
    return result.rstrip("\n")


def find_device(devices: list[dict[str, Any]], device_id: str) -> dict[str, Any] | None:
    for device in devices:
        if device.get("deviceID") == device_id:
            return device
    return None


def find_folder(folders: list[dict[str, Any]], folder_id: str) -> dict[str, Any] | None:
    for folder in folders:
        if folder.get("id") == folder_id:
            return folder
    return None


def device_name_for_prefix(devices: list[dict[str, Any]], prefix: str) -> str:
    for device in devices:
        if str(device.get("deviceID", "")).startswith(prefix):
            return str(device.get("name", ""))
    return ""


def folder_line(api: Api, folder: dict[str, Any], verbose: bool) -> str:
    folder_id = str(folder.get("id", ""))
    label = str(folder.get("label", "")) or folder_id
    if verbose and label != folder_id:
        label = f"{label} {COLOR_GRAY}({folder_id}){COLOR_RESET}"
    paused = bool(folder.get("paused"))

    if paused:
        return f"{label}: {COLOR_GRAY}paused{COLOR_RESET}"

    status_path = f"db/status?folder={folder_id.replace(' ', '+')}"
    data = api.get_json(status_path)
    if not isinstance(data, dict):
        data = {}
    status = str(data.get("state", ""))
    errors = int(data.get("errors", 0) or 0)
    need_bytes = int(data.get("needBytes", 0) or 0)

    if status == "idle":
        if errors > 0:
            rendered = f"{COLOR_RED}{errors} failed items{COLOR_RESET}"
        elif need_bytes > 0:
            rendered = (
                f"{COLOR_RED}out of sync{COLOR_RESET} "
                f"({human_bytes_iec(need_bytes)})"
            )
        else:
            rendered = f"{COLOR_GREEN}up to date{COLOR_RESET}"
    elif status in ("scanning", "syncing"):
        rendered = f"{COLOR_BLUE}{status}{COLOR_RESET}"
    elif status == "paused":
        rendered = f"{COLOR_GRAY}paused{COLOR_RESET}"
    else:
        rendered = status
    return f"{label}: {rendered}"


def status_line(api: Api, device: dict[str, Any], verbose: bool) -> str:
    device_id = str(device.get("deviceID", ""))
    name = str(device.get("name", ""))
    connection = api.get_json("system/connections").get("connections", {}).get(device_id, {})

    if connection.get("paused"):
        state = f"{COLOR_GRAY}paused{COLOR_RESET}"
    elif connection.get("connected"):
        state = f"{COLOR_GREEN}{connection.get('type', '')}{COLOR_RESET}"
    else:
        state = f"{COLOR_PURPLE}disconnected{COLOR_RESET}"

    suffix = f" {COLOR_GRAY}({device_id}){COLOR_RESET}" if verbose else ""
    return f"{name}: {state}{suffix}"


def recent_change_line(api: Api, event: dict[str, Any],
                       devices: list[dict[str, Any]],
                       folders: list[dict[str, Any]]) -> str:
    if not isinstance(event, dict):
        event = {}
    data = event.get("data", {}) if isinstance(event.get("data"), dict) else {}
    when = str(event.get("time", ""))
    path = str(data.get("path", ""))
    folder_id = str(data.get("folderID", ""))

    folder = find_folder(folders, folder_id)
    label = str(folder.get("label", "")) if folder else ""
    if not label:
        label = folder_id

    action = str(data.get("action", ""))
    action_color = "?"
    if action == "added":
        action_color = COLOR_GREEN + "+"
    elif action == "deleted":
        action_color = COLOR_RED + "-"
    elif action == "modified":
        action_color = COLOR_BLUE + "#"

    modified_by = str(data.get("modifiedBy", ""))
    device_name = device_name_for_prefix(devices, modified_by) or modified_by

    return (
        f"{format_time(when)} {COLOR_GRAY}{device_name}{COLOR_RESET} "
        f"{label} {action_color}{path}{COLOR_RESET}"
    )


def main(argv: list[str]) -> int:
    init_colors()
    verbose = bool(argv and argv[0] == "-v")
    debug = bool(os.environ.get("DEBUG"))

    key = read_api_key()
    if not key:
        eprint(
            "No API key in env. Set one of the variables SYNCTHING_API_KEY or "
            "SYNCTHING_CONFIG_FILE and try again..."
        )
        return 1

    address = os.environ.get("SYNCTHING_ADDRESS", "localhost:8384")
    api = Api(address, key)

    try:
        status = api.get_json("system/status")
        if not isinstance(status, dict):
            status = {}
    except ApiError as exc:
        eprint(f"Error from Syncthing API: {exc}")
        eprint(
            "You should probably check and change the variables SYNCTHING_API_KEY "
            "or SYNCTHING_CONFIG_FILE."
        )
        return 1

    local_device_id = str(status.get("myID", ""))
    if not local_device_id:
        eprint("Empty response from Syncthing API.")
        eprint(
            "You should probably check and change the variables SYNCTHING_ADDRESS, "
            "SYNCTHING_API_KEY or SYNCTHING_CONFIG_FILE."
        )
        return 1

    try:
        config = api.get_json("system/config")
    except ApiError as exc:
        eprint(f"Error from Syncthing API: {exc}")
        return 1

    devices = config.get("devices", []) if isinstance(config, dict) else []
    folders = config.get("folders", []) if isinstance(config, dict) else []

    local_device = find_device(devices, local_device_id)
    local_device_name = str(local_device.get("name", "")) if local_device else ""
    suffix = (
        f" {COLOR_GRAY}({local_device_id}){COLOR_RESET}" if verbose else ""
    )
    print(f"Local device: {local_device_name}{suffix}")
    print()

    print("Devices:")
    for device in devices:
        if device.get("deviceID") == local_device_id:
            continue
        print(status_line(api, device, verbose))

    print()
    print("Folders:")
    for folder in folders:
        print(folder_line(api, folder, verbose))

    print()
    print("Recent changes:")
    try:
        events = api.get_json(f"events/disk?limit={RECENT_CHANGES_LIMIT}&timeout=1")
    except ApiError as exc:
        eprint(f"Error from Syncthing API: {exc}")
        events = []
    if isinstance(events, list):
        for event in events:
            print(recent_change_line(api, event, devices, folders))

    if verbose:
        messages = get_messages(api, "system/log", "messages", "", LOG_MAX_AGE)
        print()
        print("Last log entries:")
        print(messages)

    errors = get_messages(api, "system/error", "errors", COLOR_RED)
    if errors:
        print()
        print("ERRORS:")
        print(errors)

    if debug:
        print()
        print("cached responses:")
        for path in api.cache:
            print(path)

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
