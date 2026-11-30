#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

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
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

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

# Tasker writes a <Variable> record for each global variable that currently has
# a value. The set and the values change while the phone runs, so they are
# runtime state rather than configuration and are dropped before comparison.
RUNTIME_VARIABLE_RE = re.compile(
    r"\n[ \t]*<Variable\b[^>]*/>"  # self-closing form
    r"|\n[ \t]*<Variable\b[^>]*>.*?</Variable>",
    re.DOTALL,
)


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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    payload = {"version": SECRETS_VERSION, "values": dict(sorted(values.items()))}
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        temporary = Path(handle.name)
    temporary.chmod(0o600)
    os.replace(temporary, path)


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


def strip_runtime_variables(text: str) -> str:
    """Remove Tasker's global-variable records from a data backup.

    Tasker persists the globals that currently hold a value. Date guards and
    last-run markers change constantly, and the exported set is not stable, so
    tracking them would make every ``capture`` and ``diff`` noisy. Profiles,
    scenes, and tasks still reference the variables by name.

    Examples
    --------
    >>> strip_runtime_variables('<TaskerData>\\n\\t<Variable sr="vars0">\\n\\t\\t<n>%DATE</n>\\n\\t</Variable>\\n</TaskerData>\\n')
    '<TaskerData>\\n</TaskerData>\\n'
    """
    return RUNTIME_VARIABLE_RE.sub("", text)


def redact(text: str, values: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Replace secrets in *text* with stable tokens.

    Runtime variables are dropped first so their values are never recorded as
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
    text = strip_runtime_variables(text)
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


def _xml_root(text: str) -> ET.Element:
    """Parse Tasker XML and verify its root element."""
    root = ET.fromstring(text)
    if root.tag != "TaskerData":
        raise ValueError(f"expected TaskerData root, got {root.tag!r}")
    return root


def export_profile(
    profile: ET.Element,
    tasks: dict[str, ET.Element],
    tv: str,
) -> str:
    """Serialize one profile plus its entry and exit tasks."""
    output = ET.Element("TaskerData", {"sr": "", "dvi": "1", "tv": tv})
    output.append(profile)
    for key in ("mid0", "mid1"):
        task_id = profile.findtext(key)
        if task_id and task_id in tasks:
            output.append(tasks[task_id])
    ET.indent(output, space="\t")
    body = ET.tostring(output, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def export_task(task: ET.Element, tv: str) -> str:
    """Serialize one standalone task."""
    output = ET.Element("TaskerData", {"sr": "", "dvi": "1", "tv": tv})
    output.append(task)
    ET.indent(output, space="\t")
    body = ET.tostring(output, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def _run(command: Iterable[str], *, input_text: str | None = None) -> str:
    """Run a command and return stdout, raising on failure."""
    result = subprocess.run(
        list(command),
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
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


def _phone_identity(phone: str) -> str:
    """Return the product identity of the SSH phone, if it is reachable."""
    command = "; ".join(f"getprop {prop}" for prop in IDENTITY_PROPERTIES)
    try:
        return _run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=2", phone, command]
        ).strip()
    except SystemExit:
        return ""


def _adb_identity(serial: str) -> str:
    """Return the product identity of one adb device."""
    command = "; ".join(f"getprop {prop}" for prop in IDENTITY_PROPERTIES)
    try:
        return _run(["adb", "-s", serial, "shell", command]).strip()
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
    return _run(["ssh", phone, "cat", remote])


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


def trigger_backup(args: argparse.Namespace) -> None:
    """Ask Tasker to write a fresh data backup, then wait for it to finish."""
    values = load_secrets(args.secrets)
    broadcast(
        args.phone,
        secret_value(values, BACKUP_ACTION_TOKEN),
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    time.sleep(args.wait)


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
        if BACKUP_TEMP_ID_TOKEN in values:
            remove_remote(
                args.phone,
                shared_temp_path(values, BACKUP_TEMP_ID_TOKEN, "backup"),
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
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
    raw = fresh_pull(args)
    sanitized, values = redact(raw, load_secrets(args.secrets))
    assert_clean(sanitized)
    save_secrets(args.secrets, values)
    args.tracked.parent.mkdir(parents=True, exist_ok=True)
    args.tracked.write_text(sanitized, encoding="utf-8")
    print(f"wrote {args.tracked} ({len(values)} secret values in {args.secrets})")
    return 0


def cmd_sanitize(args: argparse.Namespace) -> int:
    """Sanitize a local file."""
    raw = Path(args.input).read_text(encoding="utf-8")
    sanitized, values = redact(raw, load_secrets(args.secrets))
    assert_clean(sanitized)
    save_secrets(args.secrets, values)
    Path(args.output).write_text(sanitized, encoding="utf-8")
    print(f"wrote {args.output} ({len(values)} secret values in {args.secrets})")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Render a sanitized file back to raw XML."""
    text = Path(args.input).read_text(encoding="utf-8")
    rendered = render(
        text, load_secrets(args.secrets), allow_missing=args.allow_missing
    )
    if args.output == "-":
        sys.stdout.write(rendered)
    else:
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"wrote {args.output}")
    return 0


def cmd_project(args: argparse.Namespace) -> int:
    """Write a Tasker project export from the sanitized backup."""
    text = Path(args.input).read_text(encoding="utf-8")
    rendered = render(
        text, load_secrets(args.secrets), allow_missing=args.allow_missing
    )
    Path(args.output).write_text(project_xml(rendered, args.name), encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    """Compare the phone's current config with the tracked sanitized config."""
    raw = fresh_pull(args)
    current, _ = redact(raw, load_secrets(args.secrets))
    tracked = args.tracked.read_text(encoding="utf-8").splitlines(keepends=True)
    current_lines = current.splitlines(keepends=True)
    diff = list(
        difflib.unified_diff(
            tracked,
            current_lines,
            fromfile=str(args.tracked),
            tofile=f"{args.phone}:{args.remote}",
        )
    )
    if diff:
        sys.stdout.writelines(diff)
        return 1
    print("no differences")
    return 0


def cleanup_restore(args: argparse.Namespace) -> None:
    """Remove the rendered restore file and its shared-storage handoff."""
    values = load_secrets(args.secrets)
    if RESTORE_TEMP_ID_TOKEN in values:
        remove_remote(
            args.phone,
            shared_temp_path(values, RESTORE_TEMP_ID_TOKEN, "restore"),
            transport=args.transport,
            adb_serial=args.adb_serial,
        )
    remove_remote(
        args.phone,
        args.restore_remote,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )


def cmd_apply(args: argparse.Namespace) -> int:
    """Upload a full backup and ask Tasker to import it via the UUID trigger."""
    values = load_secrets(args.secrets)
    rendered = render(
        args.tracked.read_text(encoding="utf-8"),
        values,
        allow_missing=args.allow_missing,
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
    print(f"restore triggered; waiting {args.wait:g}s")
    time.sleep(args.wait)

    if args.no_verify:
        if not args.keep_backup:
            cleanup_restore(args)
        print(f"uploaded {args.restore_remote}; restore not verified")
        return 0

    try:
        trigger_backup(args)
        raw = pull_backup(args)
        current, _ = redact(raw, values)
        tracked = args.tracked.read_text(encoding="utf-8").splitlines(keepends=True)
        diff = list(
            difflib.unified_diff(
                tracked,
                current.splitlines(keepends=True),
                fromfile=str(args.tracked),
                tofile=f"{args.phone}:{args.remote}",
            )
        )
    finally:
        if not args.keep_backup:
            cleanup_restore(args)

    if diff:
        sys.stdout.writelines(diff)
        return 1

    print("applied; phone config matches tracked config")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Verify the tracked file contains no high-confidence secrets."""
    assert_clean(args.tracked.read_text(encoding="utf-8"))
    print(f"{args.tracked} contains no high-confidence secrets")
    return 0


def cmd_add_new(args: argparse.Namespace) -> int:
    """Import profiles and tasks that exist only in the tracked config.

    Tasker refuses to import a profile or task when its name already exists.
    This command therefore compares the tracked config with the phone's current
    backup and imports only the new entries. It is the safe update path for an
    already-configured phone; a fresh install should use ``push``.
    """
    values = load_secrets(args.secrets)
    current_text, _ = redact(fresh_pull(args), values)
    tracked_text = render(
        args.tracked.read_text(encoding="utf-8"),
        values,
        allow_missing=args.allow_missing,
    )

    current_root = _xml_root(current_text)
    tracked_root = _xml_root(tracked_text)
    current_profiles = {p.findtext("nme") for p in current_root.findall("Profile")}
    current_tasks = {t.findtext("nme") for t in current_root.findall("Task")}

    tasks_by_id = {
        task.findtext("id"): task
        for task in tracked_root.findall("Task")
        if task.findtext("id")
    }
    new_profiles = [
        profile
        for profile in tracked_root.findall("Profile")
        if profile.findtext("nme") not in current_profiles
    ]
    new_tasks = [
        task
        for task in tracked_root.findall("Task")
        if task.findtext("nme") not in current_tasks
    ]

    if args.only:
        wanted = {name.strip() for name in args.only.split(",") if name.strip()}
        new_profiles = [p for p in new_profiles if p.findtext("nme") in wanted]
        new_tasks = [t for t in new_tasks if t.findtext("nme") in wanted]

    if not new_profiles and not new_tasks:
        print("phone already has every requested profile and task")
        return 0

    tv = tracked_root.get("tv", "")
    imported: list[str] = []
    remote_files: list[str] = []
    tempdir = Path(tempfile.mkdtemp(prefix="tasker-add-"))
    try:
        for profile in new_profiles:
            name = profile.findtext("nme") or profile.get("sr") or "profile"
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")
            local = tempdir / f"{slug}.prf.xml"
            local.write_text(export_profile(profile, tasks_by_id, tv), encoding="utf-8")
            remote = f"/storage/emulated/0/{args.import_prefix}-{local.name}"
            remote_files.append(remote)
            upload(
                args.phone,
                remote,
                local.read_text(encoding="utf-8"),
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
            import_xml(
                args.phone,
                remote,
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
            imported.append(f"profile {name!r}")

        referenced = {
            profile.findtext(key)
            for profile in new_profiles
            for key in ("mid0", "mid1")
            if profile.findtext(key)
        }
        for task in new_tasks:
            task_id = task.findtext("id")
            if task_id in referenced:
                continue
            name = task.findtext("nme") or task.get("sr") or "task"
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")
            local = tempdir / f"{slug}.tsk.xml"
            local.write_text(export_task(task, tv), encoding="utf-8")
            remote = f"/storage/emulated/0/{args.import_prefix}-{local.name}"
            remote_files.append(remote)
            upload(
                args.phone,
                remote,
                local.read_text(encoding="utf-8"),
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
            import_xml(
                args.phone,
                remote,
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
            imported.append(f"task {name!r}")
    finally:
        for remote in remote_files:
            remove_remote(
                args.phone,
                remote,
                transport=args.transport,
                adb_serial=args.adb_serial,
            )
        for path in tempdir.iterdir():
            path.unlink(missing_ok=True)
        tempdir.rmdir()

    print("imported " + ", ".join(imported))
    return 0


def cmd_push(args: argparse.Namespace) -> int:
    """Render the tracked config and import it into Tasker."""
    text = args.tracked.read_text(encoding="utf-8")
    rendered = render(
        text, load_secrets(args.secrets), allow_missing=args.allow_missing
    )
    if args.full:
        upload(
            args.phone,
            args.restore_remote,
            rendered,
            transport=args.transport,
            adb_serial=args.adb_serial,
        )
        print(
            f"uploaded {args.restore_remote}; run `tasker.py apply` "
            "to trigger the UUID restore"
        )
        return 0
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
    import_xml(
        args.phone,
        args.project_remote,
        transport=args.transport,
        adb_serial=args.adb_serial,
    )
    print(f"imported {args.project_remote}")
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
        "--import-prefix",
        default="tasker-import",
        help="filename prefix for temporary import files",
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
        help="leave unresolved tokens in place instead of failing",
    )
    parser.add_argument(
        "--wait",
        type=float,
        default=5.0,
        help="seconds to wait after triggering a Tasker action (default: %(default)s)",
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

    apply_cmd = sub.add_parser(
        "apply",
        help="upload and restore the tracked config through the UUID trigger",
    )
    apply_cmd.add_argument(
        "--no-verify",
        action="store_true",
        help="do not trigger a backup and compare afterwards",
    )
    apply_cmd.set_defaults(func=cmd_apply)

    check = sub.add_parser("check", help="verify tracked config has no secrets")
    check.set_defaults(func=cmd_check)

    add_new = sub.add_parser(
        "add-new",
        help="import only profiles and tasks missing from the phone",
    )
    add_new.add_argument(
        "--only",
        help="comma-separated profile or task names to import",
    )
    add_new.set_defaults(func=cmd_add_new)

    push = sub.add_parser("push", help="render and import the tracked config")
    push.add_argument(
        "--full",
        action="store_true",
        help="upload a full backup instead of importing a project",
    )
    push.add_argument("--no-import", action="store_true", help="only upload")
    push.set_defaults(func=cmd_push)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (MissingSecretsError, ValueError, OSError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
