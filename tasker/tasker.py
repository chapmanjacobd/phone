#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""Track Tasker configuration in git without publishing device secrets.

Tasker can export its complete configuration as an XML data backup. That file
contains useful automation history, but it also contains identifiers such as
Bluetooth MAC addresses. This tool replaces those values with stable
``{{TOKEN}}`` placeholders before the XML is committed, and renders the real
values back from an untracked secrets file when the configuration is restored.

Examples:
    >>> redact("AA:BB:CC:DD:EE:FF", {})[0]
    '{{BT_MAC_1}}'
    >>> render("AA:BB:CC:DD:EE:FF", {"{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF"})
    'AA:BB:CC:DD:EE:FF'
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

from tasker_common import atomic_write

DEFAULT_PHONE = "phone"
DEFAULT_REMOTE = "/data/data/com.termux/files/home/.local/state/tasker/backup.xml"
DEFAULT_RESTORE_REMOTE = "/data/data/com.termux/files/home/.local/state/tasker/restore.xml"
DEFAULT_PROJECT_REMOTE = "/storage/emulated/0/phone.prj.xml"
DEFAULT_PROJECT_NAME = "Phone"
BACKUP_ACTION_TOKEN = "{{TASKER_BACKUP_ACTION}}"
RESTORE_ACTION_TOKEN = "{{TASKER_RESTORE_ACTION}}"
BACKUP_TEMP_ID_TOKEN = "{{TASKER_BACKUP_TEMP_ID}}"
RESTORE_TEMP_ID_TOKEN = "{{TASKER_RESTORE_TEMP_ID}}"
TERMUX_PRIVATE_PREFIX = "/data/data/com.termux/"
IMPORT_ACTIVITY = (
    "net.dinglisch.android.taskerm/"
    "com.joaomgcd.taskerm.datashare.import.ActivityImportTaskerDataFromXml"
)
TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
SECRETS_VERSION = 1

# Ordered from most specific to most generic. Each entry is (kind, regex).
# The regex must have a group named "value" that identifies the secret text.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "PRIVATE_KEY",
        re.compile(
            r"(?P<value>-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----)",
            re.DOTALL,
        ),
    ),
    (
        "URL_PASSWORD",
        re.compile(r"(?P<prefix>https?://[^/\s:@]+:)(?P<value>[^/\s@]+)(?P<suffix>@)"),
    ),
    (
        "AUTH_TOKEN",
        re.compile(
            r"(?P<prefix>(?i:authorization)\s*[:=]\s*(?i:bearer|basic)\s+)"
            r"(?P<value>[A-Za-z0-9._~+/=-]+)"
        ),
    ),
    (
        "BT_MAC",
        re.compile(
            r"(?<![0-9A-Fa-f:.-])"
            r"(?P<value>(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2})"
            r"(?![0-9A-Fa-f:.-])"
        ),
    ),
    (
        "IPV4",
        re.compile(
            r"(?<![\d.])"
            r"(?P<value>(?:25[0-5]|2[0-4]\d|1?\d?\d)"
            r"(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})"
            r"(?![\d.])"
        ),
    ),
    (
        "EMAIL",
        re.compile(r"(?<![\w.+-])(?P<value>[\w.+-]+@[\w-]+(?:\.[\w-]+)+)(?![\w.-])"),
    ),
    (
        "UUID",
        re.compile(
            r"(?i)(?P<value>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
            r"[0-9a-f]{4}-[0-9a-f]{12})"
        ),
    ),
    (
        "SECRET",
        re.compile(
            r"(?i)\b(?:api[_-]?key|token|secret|password|passwd|pwd|"
            r"authorization|cookie)\b\s*[:=]\s*[\"']?"
            r"(?P<value>(?!\{\{)(?!(?i:bearer|basic)\b)[^\"'\s,;&<>]+)"
        ),
    ),
)

# Findings that are never acceptable in the tracked XML. The generic SECRET
# pattern is intentionally omitted here because it can match prose.
MUST_REDACT = {
    "PRIVATE_KEY",
    "URL_PASSWORD",
    "AUTH_TOKEN",
    "BT_MAC",
    "IPV4",
    "EMAIL",
    "UUID",
}

# Tasker writes <Variable> records for globals and <Setting> records for its
# own preferences. Both sets and their values change with runtime state and
# Tasker versions, so they are not part of the tracked automation config.
RUNTIME_RECORD_RE = re.compile(
    r"\n[ \t]*<(?:Variable|Setting)\b[^>]*/>"  # self-closing form
    r"|\n[ \t]*<(?:Variable|Setting)\b[^>]*>.*?</(?:Variable|Setting)>",
    re.DOTALL,
)

# Tasker updates the project modification time on import, so comparing it
# would make apply verification fail forever. The field carries no automation
# meaning.
PROJECT_MTIME_RE = re.compile(r"(<mdate>)[^<]*(</mdate>)")


def normalize_volatile(text: str) -> str:
    """Blank Tasker timestamps that change without a configuration change.

    Examples
    --------
    >>> normalize_volatile("<Project><mdate>123</mdate></Project>")
    '<Project><mdate>0</mdate></Project>'
    """
    return PROJECT_MTIME_RE.sub(r"\g<1>0\g<2>", text)


class MissingSecretsError(RuntimeError):
    """Raised when the tracked XML refers to a token with no local value."""


def default_secrets_path() -> Path:
    """Return the untracked secrets file next to the tracked config."""
    return Path(__file__).with_name("secrets.json")


def default_tracked_path() -> Path:
    """Return the tracked sanitized data backup path."""
    return Path(__file__).with_name("tasker.xml")


def load_secrets(path: Path) -> dict[str, str]:
    """Load a token-to-value mapping.

    Parameters
    ----------
    path
        Versioned JSON file with a ``values`` object.

    Returns
    -------
    dict[str, str]
        Token-to-secret mapping. A missing file returns an empty mapping.
    """
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    version = data.get("version")
    if version != SECRETS_VERSION:
        raise ValueError(
            f"{path}: expected secrets version {SECRETS_VERSION}, got {version!r}"
        )
    values = data.get("values")
    if not isinstance(values, dict):
        raise ValueError(f"{path}: expected a JSON object under 'values'")
    return {str(k): str(v) for k, v in values.items()}


def save_secrets(path: Path, values: dict[str, str]) -> None:
    """Write a token-to-value mapping with private file permissions."""
    payload = {"version": SECRETS_VERSION, "values": dict(sorted(values.items()))}
    atomic_write(
        path,
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        mode=0o600,
    )


def secret_value(values: dict[str, str], token: str) -> str:
    """Return the secret stored under *token*.

    Parameters
    ----------
    values
        Token-to-secret mapping, usually from :func:`load_secrets`.
    token
        Token name such as ``{{TASKER_RESTORE_ACTION}}``.

    Returns
    -------
    str
        The rendered value.

    Raises
    ------
    SystemExit
        If *token* is missing or empty.

    Examples
    --------
    >>> secret_value({"{{TASKER_RESTORE_ACTION}}": "abc"}, "{{TASKER_RESTORE_ACTION}}")
    'abc'
    """
    value = values.get(token)
    if not value:
        raise SystemExit(f"missing {token} in secrets")
    return value


def shared_temp_path(values: dict[str, str], token: str, kind: str) -> str:
    """Return the random shared-storage handoff path for a Tasker action.

    Tasker cannot read or write Termux's private home, so it briefly exchanges
    the rendered backup or restore file with Termux through this path.

    Examples
    --------
    >>> shared_temp_path({"{{TASKER_BACKUP_TEMP_ID}}": "abc"}, "{{TASKER_BACKUP_TEMP_ID}}", "backup")
    '/storage/emulated/0/tasker-backup-abc.xml'
    """
    return f"/storage/emulated/0/tasker-{kind}-{secret_value(values, token)}.xml"


def check_private_remote(remote: str, transport: str) -> None:
    """Reject adb access to Termux app-private paths."""
    if transport == "adb" and remote.startswith(TERMUX_PRIVATE_PREFIX):
        raise SystemExit(
            f"adb cannot access Termux app-private path {remote}; "
            "use --transport ssh"
        )


def _next_token(kind: str, values: dict[str, str]) -> str:
    """Return the next unused token for a kind."""
    numbers = [
        int(match.group(1))
        for token in values
        if (match := re.fullmatch(r"\{\{" + re.escape(kind) + r"_(\d+)\}\}", token))
    ]
    return f"{{{{{kind}_{max(numbers, default=0) + 1}}}}}"


def strip_runtime_records(text: str) -> str:
    """Remove Tasker's global-variable and preference records.

    Tasker persists the globals that currently hold a value and its own
    preference records. Date guards, last-run markers, and Tasker versions
    change constantly, and the exported set is not stable, so tracking them
    would make every ``capture``, ``diff``, and ``apply`` noisy. Profiles,
    scenes, and tasks still reference variables by name.

    Examples
    --------
    >>> strip_runtime_records('<TaskerData>\\n\\t<Variable sr="vars0">\\n\\t\\t<n>%DATE</n>\\n\\t</Variable>\\n\\t<Setting sr="prefs0">\\n\\t\\t<n>lang</n>\\n\\t</Setting>\\n</TaskerData>\\n')
    '<TaskerData>\\n</TaskerData>\\n'
    """
    return RUNTIME_RECORD_RE.sub("", text)


def redact(text: str, values: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Replace secrets in *text* with stable tokens.

    Runtime records are dropped first so their values are never recorded as
    secrets and the sanitized backup only describes configuration.

    Parameters
    ----------
    text
        Raw Tasker XML or any other text.
    values
        Existing token-to-secret mapping. The mapping is not modified.

    Returns
    -------
    tuple[str, dict[str, str]]
        Sanitized text and an updated mapping.
    """
    text = strip_runtime_records(text)
    updated = dict(values)
    reverse = {value: token for token, value in updated.items()}

    for kind, pattern in SECRET_PATTERNS:

        def replace(match: re.Match[str], kind: str = kind) -> str:
            value = match.group("value")
            token = reverse.get(value)
            if token is None:
                token = _next_token(kind, updated)
                updated[token] = value
                reverse[value] = token
            prefix = match.groupdict().get("prefix") or ""
            suffix = match.groupdict().get("suffix") or ""
            return f"{prefix}{token}{suffix}"

        text = pattern.sub(replace, text)

    return text, updated


def render(
    text: str,
    values: dict[str, str],
    *,
    allow_missing: bool = False,
) -> str:
    """Replace tokens in *text* with their secret values.

    Raises
    ------
    MissingSecretsError
        If a token has no value and *allow_missing* is false.
    """
    missing: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in values:
            return values[token]
        missing.add(token)
        return token

    rendered = TOKEN_RE.sub(replace, text)
    if missing and not allow_missing:
        names = ", ".join(sorted(missing))
        raise MissingSecretsError(f"missing values for: {names}")
    return rendered


def findings(text: str, *, include_generic: bool = False) -> list[str]:
    """Return a list of human-readable unredacted findings."""
    result: list[str] = []
    for kind, pattern in SECRET_PATTERNS:
        if not include_generic and kind not in MUST_REDACT:
            continue
        for match in pattern.finditer(text):
            result.append(f"{kind}: {match.group('value')[:80]}")
    return result


def assert_clean(text: str) -> None:
    """Raise if *text* still contains a high-confidence secret."""
    found = findings(text)
    if found:
        raise SystemExit("refusing to write unredacted secrets:\n" + "\n".join(found))


def sanitize_text(raw: str, secrets: Path) -> tuple[str, dict[str, str]]:
    """Redact *raw* and persist any new values in *secrets*."""
    sanitized, values = redact(raw, load_secrets(secrets))
    assert_clean(sanitized)
    save_secrets(secrets, values)
    return sanitized, values


def project_xml(text: str, name: str = DEFAULT_PROJECT_NAME) -> str:
    """Convert a Tasker data backup into a standalone project export.

    Tasker can import a project XML through its exported import activity, while
    a full data backup has to be restored through the Tasker UI. The project
    keeps every profile and task from the backup so it can be used on a fresh
    installation.
    """
    root = ET.fromstring(text)
    if root.tag != "TaskerData":
        raise ValueError(f"expected TaskerData root, got {root.tag!r}")

    output = ET.Element(
        "TaskerData",
        {
            "sr": "",
            "dvi": root.get("dvi", "1"),
            "tv": root.get("tv", ""),
        },
    )
    dmetric = root.find("dmetric")
    if dmetric is not None:
        output.append(dmetric)

    profiles = root.findall("Profile")
    scenes = root.findall("Scene")
    tasks = root.findall("Task")

    for profile in profiles:
        output.append(profile)
    for scene in scenes:
        output.append(scene)

    now = str(int(time.time() * 1000))
    project = ET.SubElement(output, "Project", {"sr": "proj0", "ve": "2"})
    ET.SubElement(project, "cdate").text = now
    ET.SubElement(project, "mdate").text = now
    ET.SubElement(project, "name").text = name

    profile_ids = [p.findtext("id") for p in profiles if p.findtext("id")]
    task_ids = [t.findtext("id") for t in tasks if t.findtext("id")]
    scene_names = [s.findtext("nme") for s in scenes if s.findtext("nme")]
    if profile_ids:
        ET.SubElement(project, "pids").text = ",".join(profile_ids)
    if scene_names:
        ET.SubElement(project, "scenes").text = ",".join(scene_names)
    if task_ids:
        ET.SubElement(project, "tids").text = ",".join(task_ids)

    for task in tasks:
        output.append(task)

    ET.indent(output, space="\t")
    body = ET.tostring(output, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def canonical_xml(text: str) -> str:
    """Return a canonical form that ignores XML serialization details.

    Tasker rewrites the backup with its own serializer on every export, so
    insignificant differences such as ``<Int ... />`` versus ``<Int .../>`` or
    attribute order must not count as a configuration change.

    Examples
    --------
    >>> canonical_xml('<a x="1" y="2" />') == canonical_xml('<a y="2" x="1"/>')
    True
    """
    return ET.canonicalize(normalize_volatile(text))


def config_diff(
    tracked: Path, current: str, *, phone: str, remote: str
) -> list[str]:
    """Compare sanitized *current* text with the tracked config.

    Tasker's project modification time is masked because an import updates it
    without changing the automation configuration. Formatting differences that
    Tasker's own writer introduces are ignored, but any real difference is
    returned as a readable unified diff.
    """
    tracked_text = normalize_volatile(tracked.read_text(encoding="utf-8"))
    current_text = normalize_volatile(current)
    if canonical_xml(tracked_text) == canonical_xml(current_text):
        return []
    return list(
        difflib.unified_diff(
            tracked_text.splitlines(keepends=True),
            current_text.splitlines(keepends=True),
            fromfile=str(tracked),
            tofile=f"{phone}:{remote}",
        )
    )


def _run(command: Iterable[str], *, input_text: str | None = None) -> str:
    """Run a command and return stdout, raising on failure."""
    arguments = list(command)
    result = subprocess.run(
        arguments,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"command failed ({result.returncode}): {' '.join(arguments)}\n"
            f"{result.stderr.strip()}"
        )
    return result.stdout


IDENTITY_PROPERTIES = (
    "ro.product.name",
    "ro.product.model",
    "ro.product.device",
)


def _adb_device_serials() -> list[str]:
    """Return the serials of connected, ready adb devices."""
    output = _run(["adb", "devices"])
    serials: list[str] = []
    for line in output.splitlines()[1:]:
        if "\t" in line:
            serial, state = line.split("\t", 1)
        else:
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = " ".join(parts[:-1]), parts[-1]
        if state.strip() == "device":
            serials.append(serial)
    return serials


def _identity_command() -> str:
    """Return the shell command that prints the device identity properties."""
    return "; ".join(f"getprop {prop}" for prop in IDENTITY_PROPERTIES)


def _phone_identity(phone: str) -> str:
    """Return the product identity of the SSH phone, if it is reachable."""
    try:
        return _run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=2",
                phone,
                _identity_command(),
            ]
        ).strip()
    except SystemExit:
        return ""


def _adb_identity(serial: str) -> str:
    """Return the product identity of one adb device."""
    try:
        return _run(
            ["adb", "-s", serial, "shell", _identity_command()]
        ).strip()
    except SystemExit:
        return ""


def _adb_hardware_serial(serial: str) -> str:
    """Return the hardware serial reported by one adb transport."""
    try:
        return _run(["adb", "-s", serial, "shell", "getprop", "ro.serialno"]).strip()
    except SystemExit:
        return ""


def _is_wireless_adb_serial(serial: str) -> bool:
    """Return whether *serial* identifies a wireless adb transport."""
    return ":" in serial or "_adb-tls-connect._tcp" in serial


def select_adb_serial(phone: str, serial: str | None = None) -> str:
    """Return the adb device to use for *phone*.

    An explicit *serial* wins. Otherwise a lone ready device is used. With
    several devices, the SSH phone's product identity selects its adb
    transport; duplicate transports to the same phone prefer USB. Raises
    SystemExit with a ``--adb-serial`` hint when the choice stays ambiguous.
    """
    if serial:
        return serial
    devices = _adb_device_serials()
    if not devices:
        raise SystemExit("adb: no devices connected")
    if len(devices) == 1:
        return devices[0]

    identity = _phone_identity(phone)
    matches = [
        device for device in devices if identity and _adb_identity(device) == identity
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        hardware_serials = {_adb_hardware_serial(device) for device in matches}
        hardware_serials.discard("")
        if len(hardware_serials) == 1:
            usb = [d for d in matches if not _is_wireless_adb_serial(d)]
            return usb[0] if usb else matches[0]

    physical = [device for device in devices if not device.startswith("emulator-")]
    if len(physical) == 1:
        return physical[0]

    raise SystemExit(
        f"adb: cannot choose between devices {', '.join(devices)}; "
        "pass --adb-serial or set ANDROID_SERIAL"
    )


def _adb(phone: str, serial: str | None, *args: str) -> str:
    """Run an adb command against the device that belongs to *phone*."""
    return _run(["adb", "-s", select_adb_serial(phone, serial), *args])


def pull(
    phone: str,
    remote: str,
    *,
    transport: str = "ssh",
    adb_serial: str | None = None,
) -> str:
    """Read the current Tasker backup from the phone."""
    check_private_remote(remote, transport)
    if transport == "adb":
        return _adb(phone, adb_serial, "shell", "cat", remote)
    return _run(["ssh", phone, f"cat {shlex.quote(remote)}"])


def upload(
    phone: str,
    remote: str,
    text: str,
    *,
    transport: str,
    adb_serial: str | None = None,
) -> None:
    """Write text to the phone, using SSH or ADB."""
    check_private_remote(remote, transport)
    if transport == "adb":
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
            handle.write(text)
            local = handle.name
        try:
            _adb(phone, adb_serial, "push", local, remote)
        finally:
            Path(local).unlink(missing_ok=True)
        return
    parent = str(Path(remote).parent)
    _run(
        [
            "ssh",
            phone,
            f"mkdir -p {shlex.quote(parent)} && cat > {shlex.quote(remote)}",
        ],
        input_text=text,
    )


def _adb_ui_xml(phone: str, adb_serial: str | None) -> str:
    """Return the current ADB UI hierarchy."""
    _adb(phone, adb_serial, "shell", "uiautomator", "dump", "/sdcard/window.xml")
    return _adb(phone, adb_serial, "shell", "cat", "/sdcard/window.xml")


def _adb_confirm_import(phone: str, adb_serial: str | None) -> None:
    """Tap through Tasker's import confirmation dialogs over ADB."""
    serial = select_adb_serial(phone, adb_serial)
    for _ in range(8):
        ui = _adb_ui_xml(phone, serial)
        if "Import Data" not in ui and "Are you sure" not in ui:
            return
        for label in ("YES", "OK", "ALLOW"):
            match = re.search(
                rf'text="{label}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',
                ui,
            )
            if match is None:
                continue
            left, top, right, bottom = map(int, match.groups())
            _adb(
                phone,
                serial,
                "shell",
                "input",
                "tap",
                str((left + right) // 2),
                str((top + bottom) // 2),
            )
            time.sleep(0.5)
            break
        else:
            return


def remove_remote(
    phone: str,
    remote: str,
    *,
    transport: str,
    adb_serial: str | None = None,
) -> None:
    """Delete a temporary file from the phone.

    Tasker creates the shared-storage handoff files, and Android 16 scoped
    storage can stop Termux from unlinking them. Fall back to ADB for the
    shared path when SSH deletion is denied. Termux-private paths still have to
    go through SSH.
    """
    check_private_remote(remote, transport)
    if transport == "adb":
        _adb(phone, adb_serial, "shell", "rm", "-f", remote)
        return
    try:
        _run(["ssh", phone, f"rm -f {shlex.quote(remote)}"])
    except SystemExit:
        if not remote.startswith("/storage/emulated/0/"):
            raise
        print(
            f"warning: ssh could not remove {remote}; retrying with adb",
            file=sys.stderr,
        )
        _adb(phone, adb_serial, "shell", "rm", "-f", remote)


def broadcast(
    phone: str,
    action: str,
    *,
    transport: str,
    adb_serial: str | None = None,
) -> None:
    """Send a Tasker intent action to the phone."""
    if transport == "adb":
        _adb(phone, adb_serial, "shell", "am", "broadcast", "--user", "0", "-a", action)
    else:
        _run(
            [
                "ssh",
                phone,
                "am",
                "broadcast",
                "--user",
                "0",
                "-a",
                action,
            ]
        )


def import_xml(
    phone: str,
    remote: str,
    *,
    transport: str,
    adb_serial: str | None = None,
) -> None:
    """Ask Tasker's exported import activity to load an XML file."""
    args = [
        "start",
        "-W",
        "-a",
        "android.intent.action.VIEW",
        "-d",
        f"file://{remote}",
        "-t",
        "text/xml",
        IMPORT_ACTIVITY,
    ]
    if transport == "adb":
        _adb(phone, adb_serial, "shell", "am", *args)
        _adb_confirm_import(phone, adb_serial)
    else:
        _run(["ssh", phone, "am", *args])
        # The import dialog is in Tasker's UI on the phone. If this host also
        # has adb, use it to tap through even though the launch used SSH.
        if shutil.which("adb"):
            try:
                _adb_confirm_import(phone, adb_serial)
            except SystemExit:
                pass


def trigger_backup(args: argparse.Namespace) -> None:
    """Ask Tasker to write a fresh data backup, then wait for it to finish.

    The old backup is removed first so a slow Tasker write cannot be mistaken
    for a successful refresh during verification.
    """
    values = load_secrets(args.secrets)
    remove_remote(
        args.phone,
        args.remote,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    broadcast(
        args.phone,
        secret_value(values, BACKUP_ACTION_TOKEN),
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    time.sleep(args.wait)


def _remove_shared_temp(
    args: argparse.Namespace,
    values: dict[str, str],
    token: str,
    kind: str,
) -> None:
    """Remove Tasker's shared-storage handoff file when its token exists."""
    if token not in values:
        return
    remove_remote(
        args.phone,
        shared_temp_path(values, token, kind),
        transport=args.transport,
        adb_serial=args.adb_serial,
    )


def pull_backup(args: argparse.Namespace) -> str:
    """Read the Termux-home backup and remove the handoff files."""
    values = load_secrets(args.secrets)
    try:
        raw = pull(
            args.phone,
            args.remote,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )
    finally:
        _remove_shared_temp(args, values, BACKUP_TEMP_ID_TOKEN, "backup")
    if not args.keep_backup:
        remove_remote(
            args.phone,
            args.remote,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )
    return raw


def fresh_pull(args: argparse.Namespace) -> str:
    """Trigger a fresh backup unless ``--no-refresh`` is set, then read it."""
    if not args.no_refresh:
        trigger_backup(args)
    return pull_backup(args)


def cmd_capture(args: argparse.Namespace) -> int:
    """Pull the phone backup, sanitize it, and update the tracked file."""
    sanitized, values = sanitize_text(fresh_pull(args), args.secrets)
    try:
        unchanged = args.tracked.read_text(encoding="utf-8") == sanitized
    except OSError:
        unchanged = False
    if unchanged:
        print(f"{args.tracked} is unchanged")
        return 0
    write_output(args.tracked, sanitized)
    print(f"wrote {args.tracked} ({len(values)} secret values in {args.secrets})")
    return 0


def write_output(path: Path, text: str, *, private: bool = False) -> None:
    """Write a file atomically, optionally restricting access."""
    atomic_write(path, text, mode=0o600 if private else 0o644)


def render_file(
    path: Path,
    args: argparse.Namespace,
    *,
    allow_missing: bool | None = None,
) -> tuple[str, dict[str, str]]:
    """Render a sanitized file with the configured secrets.

    Importing commands pass ``allow_missing=False`` so a literal ``{{TOKEN}}``
    can never reach Tasker, regardless of the global flag.
    """
    values = load_secrets(args.secrets)
    rendered = render(
        path.read_text(encoding="utf-8"),
        values,
        allow_missing=args.allow_missing if allow_missing is None else allow_missing,
    )
    return rendered, values


def cmd_sanitize(args: argparse.Namespace) -> int:
    """Sanitize a local file."""
    sanitized, values = sanitize_text(
        Path(args.input).read_text(encoding="utf-8"), args.secrets
    )
    write_output(Path(args.output), sanitized)
    print(f"wrote {args.output} ({len(values)} secret values in {args.secrets})")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Render a sanitized file back to raw XML."""
    rendered, _ = render_file(Path(args.input), args)
    if args.output == "-":
        sys.stdout.write(rendered)
    else:
        write_output(Path(args.output), rendered, private=True)
        print(f"wrote {args.output}")
    return 0


def cmd_project(args: argparse.Namespace) -> int:
    """Write a Tasker project export from the sanitized backup."""
    rendered, _ = render_file(Path(args.input), args, allow_missing=False)
    write_output(
        Path(args.output), project_xml(rendered, args.name), private=True
    )
    print(f"wrote {args.output}")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    """Compare the phone's current config with the tracked sanitized config."""
    raw = fresh_pull(args)
    current, _ = redact(raw, load_secrets(args.secrets))
    diff = config_diff(
        args.tracked, current, phone=args.phone, remote=args.remote
    )
    if diff:
        sys.stdout.writelines(diff)
        return 1
    print("no differences")
    return 0


def cleanup_restore(
    args: argparse.Namespace, *, remove_rendered: bool = True
) -> None:
    """Remove the shared-storage handoff and optionally the rendered restore.

    The shared handoff always goes away because it contains secrets. The
    private rendered file is kept after a failed verification so the restore
    can be inspected or retried without rendering it again.
    """
    values = load_secrets(args.secrets)
    _remove_shared_temp(args, values, RESTORE_TEMP_ID_TOKEN, "restore")
    if remove_rendered:
        remove_remote(
            args.phone,
            args.restore_remote,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )


def cmd_has_restore_trigger(args: argparse.Namespace) -> int:
    """Return 0 when Tasker has the restore trigger, 1 otherwise.

    Tasker's Intent Received profiles show up as dynamic broadcast filters in
    ``dumpsys activity broadcasts``. A fresh Tasker install has none until the
    tracked project has been imported once. Match only the receiver filter
    line: the action also appears in broadcast history, which can outlive the
    Tasker configuration.

    This does not use Tasker's content provider, so it works with external
    access disabled.
    """
    action = secret_value(load_secrets(args.secrets), RESTORE_ACTION_TOKEN)
    dump = _adb(
        args.phone,
        args.adb_serial,
        "shell",
        "dumpsys",
        "activity",
        "broadcasts",
    )
    return 0 if f'Action: "{action}"' in dump else 1


def persist_live_config(
    args: argparse.Namespace, xml: str, values: dict[str, str]
) -> None:
    """Save Tasker's running configuration to disk through its editor.

    ``Import Data`` only replaces Tasker's running configuration. The editor
    keeps a separate copy loaded from disk, and that copy is the only one
    Tasker writes back. Without this step the next editor save or Tasker
    restart restores the old configuration. Tasker's ``Data > Restore`` screen
    loads a backup into the editor and the Apply checkmark saves it, so the
    on-device :mod:`restore` helper drives that screen with the live backup.
    """
    if args.transport != "ssh":
        raise SystemExit(
            "saving the restored configuration needs SSH to run "
            "tasker/restore.py on the phone"
        )
    path = shared_temp_path(values, RESTORE_TEMP_ID_TOKEN, "restore")
    upload(
        args.phone,
        path,
        xml,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    try:
        _run(
            [
                "ssh",
                args.phone,
                f'python3 "$HOME/tasker/restore.py" {shlex.quote(path)}',
            ]
        )
    finally:
        remove_remote(
            args.phone,
            path,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )


def cmd_apply(args: argparse.Namespace) -> int:
    """Upload a full backup, import it, and save it through Tasker's editor."""
    rendered, values = render_file(
        args.tracked, args, allow_missing=False
    )
    upload(
        args.phone,
        args.restore_remote,
        rendered,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    broadcast(
        args.phone,
        secret_value(values, RESTORE_ACTION_TOKEN),
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    restore_wait = max(args.wait, 10.0)
    print(f"restore triggered; waiting {restore_wait:g}s")
    time.sleep(restore_wait)

    keep_rendered = True
    persist_error: SystemExit | None = None
    diff: list[str] = []
    try:
        raw: str | None = None
        if not args.no_verify:
            trigger_backup(args)
            raw = pull_backup(args)
            current, _ = redact(raw, values)
            diff = config_diff(
                args.tracked, current, phone=args.phone, remote=args.remote
            )
        if not diff and not args.live:
            try:
                persist_live_config(
                    args, rendered if raw is None else raw, values
                )
            except SystemExit as error:
                persist_error = error
            else:
                if not args.no_verify:
                    trigger_backup(args)
                    raw = pull_backup(args)
                    current, _ = redact(raw, values)
                    diff = config_diff(
                        args.tracked,
                        current,
                        phone=args.phone,
                        remote=args.remote,
                    )
        if not diff and persist_error is None:
            keep_rendered = False
    finally:
        # The shared handoff contains secrets and always goes away, even when
        # --keep-backup asks to keep the private rendered file.
        if args.keep_backup:
            _remove_shared_temp(args, values, RESTORE_TEMP_ID_TOKEN, "restore")
        else:
            cleanup_restore(args, remove_rendered=not keep_rendered)

    if persist_error is not None:
        print(
            f"restored the running config but could not save it: {persist_error}",
            file=sys.stderr,
        )
        print(
            f"kept {args.restore_remote}; start Shizuku or unlock the "
            "phone, then retry",
            file=sys.stderr,
        )
        return 1

    if diff:
        sys.stdout.writelines(diff)
        print(
            f"restore verification failed; kept {args.restore_remote}",
            file=sys.stderr,
        )
        return 1

    if args.live:
        print(
            "applied to Tasker's running config only; it will revert on "
            "the next editor save or Tasker restart"
        )
    elif args.no_verify:
        print(f"uploaded {args.restore_remote}; restore saved but not verified")
    else:
        print("applied; phone config matches tracked config")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Verify the tracked file contains no high-confidence secrets."""
    assert_clean(args.tracked.read_text(encoding="utf-8"))
    print(f"{args.tracked} contains no high-confidence secrets")
    return 0


def cmd_push(args: argparse.Namespace) -> int:
    """Render the tracked config and import it into Tasker."""
    rendered, _ = render_file(args.tracked, args, allow_missing=False)
    project = project_xml(rendered, args.name)
    upload(
        args.phone,
        args.project_remote,
        project,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    if args.no_import:
        print(f"uploaded {args.project_remote}")
        return 0
    try:
        import_xml(
            args.phone,
            args.project_remote,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )
        print(f"imported {args.project_remote}")
    finally:
        if not args.keep_project:
            remove_remote(
                args.phone,
                args.project_remote,
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
    return 0


def cmd_secrets_prune(args: argparse.Namespace) -> int:
    """Drop stored secrets that the tracked XML no longer references."""
    tracked = args.tracked.read_text(encoding="utf-8")
    used = {match.group(0) for match in TOKEN_RE.finditer(tracked)}
    values = load_secrets(args.secrets)
    kept = {token: value for token, value in values.items() if token in used}
    removed = sorted(set(values) - set(kept))
    if not args.dry_run:
        save_secrets(args.secrets, kept)
    action = "would remove" if args.dry_run else "removed"
    print(f"{action} {len(removed)} unused secret value(s)")
    for token in removed:
        print(token)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets",
        type=Path,
        default=default_secrets_path(),
        help="untracked token-to-value JSON file (default: %(default)s)",
    )
    parser.add_argument(
        "--tracked",
        type=Path,
        default=default_tracked_path(),
        help="tracked sanitized backup (default: %(default)s)",
    )
    parser.add_argument("--phone", default=DEFAULT_PHONE, help="SSH host alias")
    parser.add_argument("--remote", default=DEFAULT_REMOTE, help="Tasker backup path")
    parser.add_argument(
        "--restore-remote",
        default=DEFAULT_RESTORE_REMOTE,
        help="full backup restore path",
    )
    parser.add_argument(
        "--project-remote",
        default=DEFAULT_PROJECT_REMOTE,
        help="Tasker project import path",
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_PROJECT_NAME,
        help="Tasker project name for project imports",
    )
    parser.add_argument(
        "--transport",
        choices=("ssh", "adb"),
        default="ssh",
        help="how to reach the phone",
    )
    parser.add_argument(
        "--adb-serial",
        default=os.environ.get("ANDROID_SERIAL"),
        help="adb device serial when several devices are connected "
        "(default: $ANDROID_SERIAL)",
    )
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="render only: leave unresolved tokens in place instead of failing",
    )
    parser.add_argument(
        "--wait",
        type=float,
        default=5.0,
        help="seconds to wait after triggering a Tasker action; apply waits "
        "at least 10 (default: %(default)s)",
    )
    parser.add_argument(
        "--keep-backup",
        action="store_true",
        help="leave the rendered backup files on the phone",
    )
    parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="use the existing phone backup instead of triggering a new one",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser(
        "capture", help="pull, sanitize, and save the phone backup"
    )
    capture.set_defaults(func=cmd_capture)

    sanitize = sub.add_parser("sanitize", help="sanitize a local XML file")
    sanitize.add_argument("input")
    sanitize.add_argument("-o", "--output", required=True)
    sanitize.set_defaults(func=cmd_sanitize)

    render_cmd = sub.add_parser("render", help="render a sanitized XML file")
    render_cmd.add_argument("input")
    render_cmd.add_argument("-o", "--output", default="-")
    render_cmd.set_defaults(func=cmd_render)

    project = sub.add_parser("project", help="write a Tasker project export")
    project.add_argument("input")
    project.add_argument("-o", "--output", required=True)
    project.set_defaults(func=cmd_project)

    diff = sub.add_parser("diff", help="compare phone config with tracked config")
    diff.set_defaults(func=cmd_diff)

    restore_trigger = sub.add_parser(
        "has-restore-trigger",
        help="check whether Tasker has the restore trigger installed",
    )
    restore_trigger.set_defaults(func=cmd_has_restore_trigger)

    apply_cmd = sub.add_parser(
        "apply",
        help="upload and restore the tracked config through the UUID trigger",
    )
    apply_cmd.add_argument(
        "--live",
        action="store_true",
        help="only update Tasker's running config; do not save it through "
        "the editor, so it reverts on the next editor save or restart",
    )
    apply_cmd.add_argument(
        "--no-verify",
        action="store_true",
        help="do not trigger a backup and compare afterwards",
    )
    apply_cmd.set_defaults(func=cmd_apply)

    check = sub.add_parser("check", help="verify tracked config has no secrets")
    check.set_defaults(func=cmd_check)

    prune = sub.add_parser(
        "secrets-prune",
        help="remove secret values no longer referenced by the tracked config",
    )
    prune.add_argument(
        "--dry-run",
        action="store_true",
        help="report unused tokens without rewriting the secrets file",
    )
    prune.set_defaults(func=cmd_secrets_prune)

    push = sub.add_parser("push", help="render and import the tracked config")
    push.add_argument(
        "--no-import", action="store_true", help="only upload the project"
    )
    push.add_argument(
        "--keep-project",
        action="store_true",
        help="leave the rendered project on the phone after import",
    )
    push.set_defaults(func=cmd_push)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (MissingSecretsError, ET.ParseError, ValueError, OSError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
