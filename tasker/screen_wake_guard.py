#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Record why Android woke the screen, and optionally turn it back off.

Android records why it left doze in the system log:

    PowerManagerService: Waking up from Dozing (uid=1000,
      reason=WAKE_REASON_PLUGGED_IN,
      details=android.server.power:PLUGGED:true)...

A power-button wake uses ``WAKE_REASON_POWER_BUTTON`` with
``android.policy:POWER``. A camera button, lift, tilt, tap, or unfold uses its
own reason. A fingerprint unlock may use ``WAKE_REASON_BIOMETRIC``, or the
vendor's ``WAKE_REASON_UNKNOWN`` with ``android.policy:FINGERPRINT`` in the
details. ``WAKE_REASON_APPLICATION`` is how apps, alarms, and shell commands
wake the screen; only a full-screen alarm or call intent is kept on. The helper
reads the newest line, allows the user reasons and alarm intents, and sends
KEYCODE_SLEEP for everything else.

The helper runs from Tasker on the Display On event and prints at most one
Tasker-friendly line::

    blocked|WAKE_REASON_PLUGGED_IN|android.server.power:PLUGGED:true|screen off
    would-block|WAKE_REASON_PLUGGED_IN|android.server.power:PLUGGED:true|screen on
    error|android|logcat|logcat is unavailable (is Termux READ_LOGS granted?)

The tracked Tasker task runs ``classify --local --record-only``, which logs
each machine wake as ``would-block`` and leaves the screen on. Remove
``--record-only`` to sleep machine wakes again.

It fails open. If the wake reason cannot be read, the screen stays on and an
error is reported at most once per hour. Every wake is appended to
``~/.local/state/tasker/wake-reasons.jsonl`` for auditing, including the
non-user wakes that are allowed and the wakes whose reason could not be read.
The ``stats`` command groups those non-user wakes by local ISO week and reason.

Examples
--------
>>> wake = parse_wake(
...     "PowerManagerService: Waking up from Dozing (uid=1000, "
...     "reason=WAKE_REASON_POWER_BUTTON, details=android.policy:POWER)..."
... )
>>> wake.reason
'WAKE_REASON_POWER_BUTTON'
>>> classify(wake, GuardConfig())
'user'
>>> classify(Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true"), GuardConfig())
'machine'
>>> classify(Wake("WAKE_REASON_APPLICATION", "PowerManagerShellCommand"), GuardConfig())
'application'
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

LOGGER = logging.getLogger("screen_wake_guard")

STATE_VERSION = 1
DEFAULT_STATE = Path.home() / ".local/state/tasker/wake-guard.json"
DEFAULT_LOG = Path.home() / ".local/state/tasker/wake-reasons.jsonl"
DEFAULT_LOOKBACK_SECONDS = 30
DEFAULT_NOTICE_COOLDOWN_SECONDS = 60 * 60.0
DEFAULT_ERROR_REPEAT_SECONDS = 60 * 60.0
DEFAULT_MAX_SCREEN_OFFS = 5
DEFAULT_SCREEN_OFF_WINDOW_SECONDS = 60.0
DEFAULT_RATE_NOTICE_SECONDS = 5 * 60.0
DEFAULT_STATS_LIMIT = 10
SLEEP_KEYCODE = 223

# Reasons that require the user to touch or physically move the phone.
USER_REASONS = (
    "WAKE_REASON_BIOMETRIC",
    "WAKE_REASON_CAMERA_LAUNCH",
    "WAKE_REASON_LIFT",
    "WAKE_REASON_POWER_BUTTON",
    "WAKE_REASON_TAP",
    "WAKE_REASON_WAKE_KEY",
)
MACHINE_REASONS = (
    "WAKE_REASON_DISPLAY_GROUP_ADDED",
    "WAKE_REASON_DISPLAY_GROUP_TURNED_ON",
    "WAKE_REASON_DOCK",
    "WAKE_REASON_DREAM_FINISHED",
    "WAKE_REASON_GESTURE",
    "WAKE_REASON_HDMI",
    "WAKE_REASON_LID",
    "WAKE_REASON_PLUGGED_IN",
    "WAKE_REASON_TILT",
    "WAKE_REASON_UNFOLD_DEVICE",
    "WAKE_REASON_WAKE_MOTION",
)
# Some vendor fingerprint unlocks report WAKE_REASON_UNKNOWN with a fingerprint
# detail instead of WAKE_REASON_BIOMETRIC. The user still unlocked the phone.
USER_DETAIL_PREFIXES = ("android.policy:FINGERPRINT",)
# Alarms and incoming calls reach the screen through a full-screen intent and
# carry this detail. Other application wakes, such as shell commands, are not a
# reason to keep the screen on.
ALARM_DETAIL_PREFIXES = ("com.android.systemui:full_screen_intent",)
APPLICATION_REASON = "WAKE_REASON_APPLICATION"

_WAKE_RE = re.compile(
    r"reason=(WAKE_REASON_[A-Z_]+),\s*details=([^)\s]+)"
)
_WAKE_UI_RE = re.compile(r"WakeUpreason\s*=\s*(WAKE_REASON_[A-Z_]+)")
_SECTION_RE = re.compile(r"^##(?P<name>[A-Z]+)$", re.MULTILINE)
_SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z0-9_.]+$")


@dataclass(frozen=True)
class Wake:
    """The newest wake reason found in the system log."""

    reason: str
    details: str


@dataclass(frozen=True)
class GuardConfig:
    """Rules for deciding whether a wake was initiated by the user."""

    allow_reasons: frozenset[str] = field(default_factory=lambda: frozenset(USER_REASONS))
    allow_details: frozenset[str] = field(
        default_factory=lambda: frozenset(USER_DETAIL_PREFIXES)
    )
    alarm_details: frozenset[str] = field(
        default_factory=lambda: frozenset(ALARM_DETAIL_PREFIXES)
    )
    block_unknown: bool = True
    enabled: bool = True
    max_screen_offs: int = DEFAULT_MAX_SCREEN_OFFS
    screen_off_window: float = DEFAULT_SCREEN_OFF_WINDOW_SECONDS


@dataclass(frozen=True)
class WakeTally:
    """How often one wake reason and detail appeared during a week."""

    reason: str
    details: str
    count: int


@dataclass(frozen=True)
class WeekTally:
    """The non-user wakes recorded during one local ISO week."""

    week: str
    total: int
    wakes: tuple[WakeTally, ...]


def parse_sections(text: str) -> dict[str, str]:
    """Split sectioned collector output into a name-to-text mapping.

    Examples
    --------
    >>> parse_sections("##WAKE\\nline\\n##FOCUS\\nfocus\\n")
    {'WAKE': 'line\\n', 'FOCUS': 'focus\\n'}
    """
    matches = list(_SECTION_RE.finditer(text))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group("name")] = text[match.end() : end].lstrip("\n")
    return sections


def parse_wake(text: str) -> Wake | None:
    """Return the newest wake reason from ``logcat`` or ``dumpsys`` text.

    Examples
    --------
    >>> parse_wake(
    ...     "PowerManagerService: Waking up from Dozing "
    ...     "(reason=WAKE_REASON_PLUGGED_IN, details=android.server.power:PLUGGED:true)"
    ... ) == Wake("WAKE_REASON_PLUGGED_IN", "android.server.power:PLUGGED:true")
    True
    >>> parse_wake("nothing") is None
    True
    """
    lines = [
        line
        for line in text.splitlines()
        if "Waking up from" in line or "WakeUpreason" in line
    ]
    for line in reversed(lines):
        match = _WAKE_RE.search(line)
        if match:
            return Wake(match.group(1), match.group(2).strip())
        match = _WAKE_UI_RE.search(line)
        if match:
            details = ""
            detail = re.search(r"WakeUpdetail\s*=\s*([^,]+)", line)
            if detail:
                details = detail.group(1).strip()
            return Wake(match.group(1), details)
    return None


def classify(wake: Wake | None, config: GuardConfig) -> str:
    """Return ``user``, ``alarm``, ``application``, ``machine``, or ``unreadable``.

    Application wakes are kept on only for a full-screen alarm or call intent.
    Other application wakes are machine wakes, and notification wakes are
    already disabled by the system setting.

    Examples
    --------
    >>> classify(Wake("WAKE_REASON_POWER_BUTTON", "android.policy:POWER"), GuardConfig())
    'user'
    >>> classify(Wake("WAKE_REASON_PLUGGED_IN", "PLUGGED:true"), GuardConfig())
    'machine'
    >>> classify(Wake("WAKE_REASON_GESTURE", "android.policy:GESTURE"), GuardConfig())
    'machine'
    >>> classify(Wake("WAKE_REASON_APPLICATION", "PowerManagerShellCommand"), GuardConfig())
    'application'
    >>> classify(
    ...     Wake(
    ...         "WAKE_REASON_APPLICATION",
    ...         "com.android.systemui:full_screen_intent",
    ...     ),
    ...     GuardConfig(),
    ... )
    'alarm'
    >>> classify(
    ...     Wake("WAKE_REASON_UNKNOWN", "android.policy:FINGERPRINT:finishCallBack:app"),
    ...     GuardConfig(),
    ... )
    'user'
    """
    if wake is None:
        return "unreadable"
    if wake.reason in config.allow_reasons:
        return "user"
    if any(wake.details.startswith(prefix) for prefix in config.allow_details):
        return "user"
    if any(wake.details.startswith(prefix) for prefix in config.alarm_details):
        return "alarm"
    if wake.reason == APPLICATION_REASON:
        return "application"
    if wake.reason in MACHINE_REASONS:
        return "machine"
    return "machine" if config.block_unknown else "unknown"


def new_state() -> dict[str, object]:
    """Return an empty guard state document."""
    return {
        "version": STATE_VERSION,
        "enabled": True,
        "allow_reasons": [],
        "block_unknown": True,
        "screen_off_times": [],
        "last_notice_at": 0.0,
        "last_error_at": 0.0,
        "last_rate_notice": 0.0,
        "rish_retry_at": 0.0,
    }


def load_state(path: Path) -> dict[str, object]:
    """Load the guard state, tolerating a missing or partial document."""
    if not path.exists():
        return new_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOGGER.warning("ignoring unreadable state %s: %s", path, error)
        return new_state()
    if not isinstance(data, dict):
        return new_state()
    state = new_state()
    state.update(data)
    if not isinstance(state.get("allow_reasons"), list):
        state["allow_reasons"] = []
    times = state.get("screen_off_times")
    if isinstance(times, list):
        state["screen_off_times"] = [
            float(value) for value in times if isinstance(value, (int, float))
        ]
    else:
        state["screen_off_times"] = []
    return state


def save_state(path: Path, state: dict[str, object]) -> None:
    """Write guard state atomically with private permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        LOGGER.debug("could not restrict %s", path.parent)
    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        handle.write(payload)
        temporary = Path(handle.name)
    temporary.chmod(0o600)
    os.replace(temporary, path)


def guard_config(state: dict[str, object]) -> GuardConfig:
    """Build the effective guard configuration from the saved state."""
    extra_reasons = state.get("allow_reasons")
    extra_reasons = (
        {str(value) for value in extra_reasons}
        if isinstance(extra_reasons, list)
        else set()
    )
    return GuardConfig(
        allow_reasons=frozenset(USER_REASONS) | extra_reasons,
        block_unknown=bool(state.get("block_unknown", True)),
        enabled=bool(state.get("enabled", True)),
    )


def append_log(path: Path, record: dict[str, object]) -> None:
    """Append one JSON record to the wake history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        LOGGER.debug("could not restrict %s", path.parent)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    path.chmod(0o600)


def read_records(path: Path) -> list[dict[str, object]]:
    """Read the JSONL wake log, skipping blank and malformed lines."""
    if not path.exists():
        return []
    records: list[dict[str, object]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            LOGGER.warning("ignoring malformed line %d in %s", number, path)
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def week_label(when: datetime) -> str:
    """Return the local ISO year-week for a datetime.

    Examples
    --------
    >>> week_label(datetime(2026, 11, 29, 23, 0))
    '2026-W48'
    >>> week_label(datetime(2026, 11, 30, 0, 1))
    '2026-W49'
    """
    iso = when.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def weekly_wake_summary(
    records: Iterable[dict[str, object]],
    *,
    weeks: int = 0,
) -> list[WeekTally]:
    """Count non-user wakes by ISO week, reason, and details, newest first.

    Wakes started by the user and full-screen alarms or calls are excluded.
    Other application wakes are kept because they were not started by the user,
    and unreadable wakes are kept because they could not be attributed either
    way.

    Examples
    --------
    >>> records = [
    ...     {"at": 0.0, "reason": "WAKE_REASON_PLUGGED_IN",
    ...      "details": "PLUGGED:true", "kind": "machine"},
    ...     {"at": 0.0, "reason": "WAKE_REASON_POWER_BUTTON",
    ...      "details": "POWER", "kind": "user"},
    ... ]
    >>> weekly_wake_summary(records)[0].total
    1
    """
    grouped: dict[str, Counter[tuple[str, str]]] = {}
    for record in records:
        if record.get("kind") in ("user", "alarm"):
            continue
        at = record.get("at")
        if not isinstance(at, (int, float)):
            continue
        reason = str(record.get("reason") or "unknown")
        details = str(record.get("details") or "")
        week = week_label(datetime.fromtimestamp(float(at)))
        grouped.setdefault(week, Counter())[(reason, details)] += 1

    ordered = sorted(grouped.items(), reverse=True)
    if weeks > 0:
        ordered = ordered[:weeks]
    return [
        WeekTally(
            week=week,
            total=sum(counts.values()),
            wakes=tuple(
                WakeTally(reason, details, count)
                for (reason, details), count in sorted(
                    counts.items(), key=lambda item: (-item[1], item[0])
                )
            ),
        )
        for week, counts in ordered
    ]


def format_week_tally(week: WeekTally, *, limit: int) -> list[str]:
    """Render one week as a heading and one line per wake reason."""
    noun = "wake" if week.total == 1 else "wakes"
    shown = week.wakes if limit <= 0 else week.wakes[:limit]
    lines = [f"{week.week}  {week.total} non-user {noun}"]
    lines.extend(
        f"  {tally.count:6d}  {tally.reason}  {tally.details}" for tally in shown
    )
    hidden = len(week.wakes) - len(shown)
    if hidden > 0:
        lines.append(f"  ... {hidden} more")
    return lines


def event_field(value: str) -> str:
    """Keep one event on one line with no field separator."""
    return " ".join(str(value).replace("|", "/").split())


def format_reason(reason: str) -> str:
    """Drop the ``WAKE_REASON_`` prefix for compact notifications.

    Examples
    --------
    >>> format_reason("WAKE_REASON_PLUGGED_IN")
    'PLUGGED_IN'
    """
    return reason.removeprefix("WAKE_REASON_")


def find_rish() -> str | None:
    """Return the rish executable, including Termux's $HOME/bin fallback."""
    found = shutil.which("rish")
    if found:
        return found
    candidate = Path.home() / "bin" / "rish"
    return str(candidate) if candidate.is_file() else None


def shell_prefixes(shell: str | None) -> list[list[str]]:
    """Return shell prefixes to try, preferring the local Termux shell."""
    if shell:
        return [shlex.split(shell)]
    prefixes: list[list[str]] = [["sh", "-c"]]
    rish = find_rish()
    if rish:
        prefixes.append([rish, "-c"])
    return prefixes


def run_script(
    script: str, prefix: list[str], *, timeout: float = 15.0
) -> subprocess.CompletedProcess[str]:
    """Run *script* through a shell prefix, merging stdout and stderr.

    Shizuku's rish forwards remote output to either the local stdout or stderr
    depending on how the remote shell schedules each command. Both streams are
    part of the collector output here.
    """
    LOGGER.debug("running %s -c %s", " ".join(prefix), script)
    return subprocess.run(
        [*prefix, script],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
        check=False,
    )


def collect(
    script: str,
    *,
    shell: str | None = None,
    timeout: float = 15.0,
    marker: str = "",
    error_marker: str = "",
) -> tuple[str, str]:
    """Run a collector script, returning its output and any diagnostic text.

    *marker* is the section header the script prints first. Output without it
    is a failed read, not an empty log. *error_marker* lets the script report a
    read failure even when it still printed the section header.
    """
    diagnostics: list[str] = []
    for prefix in shell_prefixes(shell):
        try:
            result = run_script(script, prefix, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            diagnostics.append(f"{' '.join(prefix)}: {error}")
            continue
        output = result.stdout
        if error_marker and error_marker in output:
            diagnostics.append(f"{' '.join(prefix)}: {output.strip()}")
            continue
        if marker and marker not in output:
            message = output.strip() or (
                f"exit code {result.returncode}; no logcat data "
                "(is Termux READ_LOGS granted?)"
            )
            diagnostics.append(f"{' '.join(prefix)}: {message}")
            continue
        if output.strip():
            return output, ""
        if result.returncode == 0:
            return "", ""
        diagnostics.append(
            f"{' '.join(prefix)}: exit code {result.returncode}; "
            "no logcat data (is Termux READ_LOGS granted?)"
        )
    return "", "; ".join(diagnostics) or "no output from logcat"


def collection_script(lookback_seconds: int) -> str:
    """Return the shell script that reads the newest wake reason.

    Wake lines are not always logged under the exact ``PowerManagerService``
    tag. HyperOS uses ``PowerManagerServiceImpl`` and also has vendor lines
    with ``WakeUpreason``. Read the whole buffer and grep for both formats
    instead of filtering by one tag.
    """
    lookback = max(1, int(lookback_seconds))
    return (
        "if [ ! -x /system/bin/logcat ]; then\n"
        "  echo 'logcat is unavailable (is Termux READ_LOGS granted?)' >&2\n"
        "  echo '##LOGCAT_ERROR' >&2\n"
        "  exit 1\n"
        "fi\n"
        "echo '##WAKE'\n"
        f"since=$(date -d @$(( $(date +%s) - {lookback} )) "
        "+'%m-%d %H:%M:%S.000')\n"
        'err=$(mktemp) || err=\n'
        'trap \'[ -z "$err" ] || rm -f "$err"\' EXIT\n'
        'if [ -n "$err" ]; then\n'
        '  if ! output=$(/system/bin/logcat -d -b system -b main '
        '-T "$since" 2>"$err"); then\n'
        '    cat "$err" >&2\n'
        "    echo '##LOGCAT_ERROR' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "  if grep -qiE 'permission denied|failed to clear output buffer|"
        "unable to open log device' \"$err\"; then\n"
        '    cat "$err" >&2\n'
        "    echo '##LOGCAT_ERROR' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "else\n"
        '  if ! output=$(/system/bin/logcat -d -b system -b main '
        '-T "$since" 2>&1); then\n'
        '    printf "%s\\n" "$output" >&2\n'
        "    echo '##LOGCAT_ERROR' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "fi\n"
        "printf '%s\\n' \"$output\" "
        "| grep -E 'Waking up from|WakeUpreason' | tail -3 || true"
    )


def sleep_screen(
    *, shell: str | None = None, timeout: float = 10.0
) -> tuple[bool, str]:
    """Send KEYCODE_SLEEP through the Android shell."""
    script = f"input keyevent {SLEEP_KEYCODE}"
    for prefix in shell_prefixes(shell):
        try:
            result = run_script(script, prefix, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            LOGGER.warning("%s failed: %s", " ".join(prefix), error)
            continue
        if result.returncode == 0:
            return True, ""
        LOGGER.warning(
            "sleep via %s failed: %s",
            " ".join(prefix),
            result.stdout.strip(),
        )
    return False, "input keyevent failed"


def read_observation(
    args: argparse.Namespace,
) -> tuple[Wake | None, str]:
    """Read the newest wake reason."""
    if args.input:
        text = Path(args.input).read_text(encoding="utf-8")
        sections = parse_sections(text)
        return parse_wake(sections.get("WAKE", text)), ""
    text, diagnostic = collect(
        collection_script(args.lookback),
        shell=args.shell,
        timeout=args.shell_timeout,
        marker="##WAKE",
        error_marker="##LOGCAT_ERROR",
    )
    if not text.strip():
        return None, diagnostic or "no logcat data"
    sections = parse_sections(text)
    return parse_wake(sections.get("WAKE", "")), ""


def screen_off_allowed(
    state: dict[str, object],
    now: float,
    *,
    limit: int = DEFAULT_MAX_SCREEN_OFFS,
    window: float = DEFAULT_SCREEN_OFF_WINDOW_SECONDS,
) -> bool:
    """Reserve one Tasker-initiated screen-off, or refuse when over the limit.

    A loop between an app waking the screen and the guard sleeping it should
    stop after ``limit`` attempts in ``window`` seconds. Allowed attempts are
    recorded in the state file; a refused attempt does not add to the list.
    """
    times = state.get("screen_off_times")
    values = (
        [float(value) for value in times if isinstance(value, (int, float))]
        if isinstance(times, list)
        else []
    )
    cutoff = now - window
    values = [value for value in values if value >= cutoff]
    if len(values) >= limit:
        state["screen_off_times"] = values
        return False
    values.append(now)
    state["screen_off_times"] = values
    return True


def decide(
    state: dict[str, object],
    wake: Wake | None,
    *,
    now: float,
    dry_run: bool,
    report: bool,
    notice_cooldown: float,
    sleeper: Callable[[], tuple[bool, str]],
    log_path: Path,
    diagnostic: str = "",
) -> list[str]:
    """Classify one wake and sleep the screen when it was machine-initiated."""
    config = guard_config(state)
    if not config.enabled:
        LOGGER.debug("guard disabled")
        return []

    kind = classify(wake, config)
    reason = wake.reason if wake else "unreadable"
    details = wake.details if wake else ""
    record: dict[str, object] = {
        "at": now,
        "reason": reason,
        "details": details,
        "kind": kind,
        "action": "allowed",
    }

    if kind in ("user", "alarm", "unknown"):
        append_log(log_path, record)
        if report:
            return [
                f"allowed|{event_field(format_reason(reason))}|{event_field(details)}"
            ]
        return []

    if kind == "unreadable":
        record["action"] = "failed-open"
        record["diagnostic"] = diagnostic
        append_log(log_path, record)
        last_error = state.get("last_error_at")
        last_error = (
            float(last_error) if isinstance(last_error, (int, float)) else 0.0
        )
        if last_error and now - last_error < DEFAULT_ERROR_REPEAT_SECONDS:
            return []
        state["last_error_at"] = now
        return [
            (
                f"error|android|logcat|"
                f"{event_field(diagnostic or 'wake reason unavailable')}"
            )
        ]

    if dry_run:
        record["action"] = "would-sleep"
        append_log(log_path, record)
        return [
            (
                f"would-block|{event_field(format_reason(reason))}|"
                f"{event_field(details)}|screen on"
            )
        ]

    if not screen_off_allowed(
        state,
        now,
        limit=config.max_screen_offs,
        window=config.screen_off_window,
    ):
        record["action"] = "rate-limited"
        append_log(log_path, record)
        last_rate = state.get("last_rate_notice")
        last_rate = (
            float(last_rate) if isinstance(last_rate, (int, float)) else 0.0
        )
        if last_rate and now - last_rate < DEFAULT_RATE_NOTICE_SECONDS:
            return []
        state["last_rate_notice"] = now
        return [
            (
                f"error|android|rate|"
                f"screen-off limit reached "
                f"({config.max_screen_offs}/{config.screen_off_window:g}s)"
            )
        ]

    ok, message = sleeper()
    record["action"] = "slept" if ok else "sleep-failed"
    if not ok:
        record["error"] = message
    append_log(log_path, record)
    if not ok:
        return [f"error|android|sleep|{event_field(message)}"]

    last_notice = state.get("last_notice_at")
    last_notice = (
        float(last_notice) if isinstance(last_notice, (int, float)) else 0.0
    )
    if last_notice and now - last_notice < notice_cooldown:
        return []
    state["last_notice_at"] = now
    return [
        (
            f"blocked|{event_field(format_reason(reason))}|"
            f"{event_field(details)}|screen off"
        )
    ]


def rish_allowed(state: dict[str, object], now: float, shell: str | None) -> bool:
    """Return whether this check should try rish."""
    if shell is not None:
        return True
    retry_at = state.get("rish_retry_at")
    retry_at = float(retry_at) if isinstance(retry_at, (int, float)) else 0.0
    return now >= retry_at


def cmd_check(args: argparse.Namespace) -> int:
    """Check the newest wake and act on it."""
    state = load_state(args.state)
    if not bool(state.get("enabled", True)):
        return 0
    now = args.now if args.now is not None else time.time()
    if args.shell is None and not rish_allowed(state, now, args.shell):
        args.shell = "sh -c"
    wake, diagnostic = read_observation(args)
    if wake is None and args.input is None and args.shell is None:
        state["rish_retry_at"] = now + DEFAULT_NOTICE_COOLDOWN_SECONDS
    elif wake is not None:
        state["rish_retry_at"] = 0.0

    def sleeper() -> tuple[bool, str]:
        return sleep_screen(shell=args.shell, timeout=args.shell_timeout)

    events = decide(
        state,
        wake,
        now=now,
        dry_run=args.dry_run,
        report=args.report,
        notice_cooldown=args.notice_cooldown,
        sleeper=sleeper,
        log_path=args.log,
        diagnostic=diagnostic,
    )
    if not args.dry_run:
        save_state(args.state, state)
    for event in events:
        print(event)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Print the most recent wake records."""
    if not args.log.exists() or args.count <= 0:
        return 0
    lines = args.log.read_text(encoding="utf-8").splitlines()
    for line in lines[-args.count :]:
        print(line)
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    """Print non-user wakes grouped by week and reason."""
    summaries = weekly_wake_summary(read_records(args.log), weeks=args.weeks)
    if args.json:
        payload = {
            "weeks": [
                {
                    "week": week.week,
                    "total": week.total,
                    "wakes": [
                        {
                            "reason": tally.reason,
                            "details": tally.details,
                            "count": tally.count,
                        }
                        for tally in (
                            week.wakes if args.limit <= 0 else week.wakes[: args.limit]
                        )
                    ],
                }
                for week in summaries
            ]
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not summaries:
        print("no non-user wakes logged")
        return 0
    for week in summaries:
        print("\n".join(format_week_tally(week, limit=args.limit)))
    return 0


def cmd_classify(args: argparse.Namespace) -> int:
    """Classify a wake line from stdin or from the local logcat buffer."""
    state = load_state(args.state)
    config = guard_config(state)
    if not config.enabled:
        return 0
    now = args.now if args.now is not None else time.time()
    diagnostic = ""
    if args.stdin:
        text = sys.stdin.read()
    elif args.local:
        text, diagnostic = collect(
            collection_script(args.lookback),
            shell=args.shell,
            timeout=args.shell_timeout,
            marker="##WAKE",
            error_marker="##LOGCAT_ERROR",
        )
    elif args.input:
        text = Path(args.input).read_text(encoding="utf-8")
    else:
        text = ""
    wake = parse_wake(text)
    kind = classify(wake, config)
    reason = wake.reason if wake else "unreadable"
    details = wake.details if wake else ""
    record: dict[str, object] = {
        "at": now,
        "reason": reason,
        "details": details,
        "kind": kind,
        "action": "allowed",
    }
    if kind in ("machine", "application"):
        if args.record_only:
            record["action"] = "would-block"
            append_log(args.log, record)
            if args.report:
                print(
                    f"would-block|{event_field(format_reason(reason))}|"
                    f"{event_field(details)}"
                )
            return 0
        if not screen_off_allowed(
            state,
            now,
            limit=config.max_screen_offs,
            window=config.screen_off_window,
        ):
            record["action"] = "rate-limited"
            append_log(args.log, record)
            last_rate = state.get("last_rate_notice")
            last_rate = (
                float(last_rate) if isinstance(last_rate, (int, float)) else 0.0
            )
            if last_rate and now - last_rate < DEFAULT_RATE_NOTICE_SECONDS:
                save_state(args.state, state)
                return 0
            state["last_rate_notice"] = now
            save_state(args.state, state)
            print(
                f"error|android|rate|screen-off limit reached "
                f"({config.max_screen_offs}/{config.screen_off_window:g}s)"
            )
            return 0
        record["action"] = "block"
        append_log(args.log, record)
        save_state(args.state, state)
        print(
            f"block|{event_field(format_reason(reason))}|{event_field(details)}"
        )
        return 0
    if kind == "unreadable":
        record["action"] = "failed-open"
        record["diagnostic"] = diagnostic
        append_log(args.log, record)
        last_error = state.get("last_error_at")
        last_error = (
            float(last_error) if isinstance(last_error, (int, float)) else 0.0
        )
        if last_error and now - last_error < DEFAULT_ERROR_REPEAT_SECONDS:
            if args.local:
                save_state(args.state, state)
            return 0
        state["last_error_at"] = now
        save_state(args.state, state)
        message = diagnostic or "wake reason unavailable"
        print(f"error|android|logcat|{event_field(message)}")
        return 0
    append_log(args.log, record)
    if args.report:
        print(
            f"allow|{kind}|{event_field(format_reason(reason))}|"
            f"{event_field(details)}"
        )
    if args.local:
        save_state(args.state, state)
    return 0


def cmd_sleep(args: argparse.Namespace) -> int:
    """Sleep the screen through a privileged shell."""
    ok, message = sleep_screen(shell=args.shell, timeout=args.shell_timeout)
    if ok:
        print("slept")
        return 0
    print(f"error|android|sleep|{event_field(message)}")
    return 1


def cmd_status(args: argparse.Namespace) -> int:
    """Print the effective guard configuration and counters."""
    state = load_state(args.state)
    config = guard_config(state)
    summary = {
        "enabled": config.enabled,
        "block_unknown": config.block_unknown,
        "allow_reasons": sorted(config.allow_reasons),
        "allow_details": sorted(config.allow_details),
        "alarm_details": sorted(config.alarm_details),
        "last_notice_at": state["last_notice_at"],
        "last_error_at": state["last_error_at"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def cmd_allow_reason(args: argparse.Namespace) -> int:
    """Allow an additional WAKE_REASON."""
    state = load_state(args.state)
    stored = state.get("allow_reasons")
    values = {str(value) for value in stored} if isinstance(stored, list) else set()
    values.add(args.reason)
    state["allow_reasons"] = sorted(values)
    save_state(args.state, state)
    print(f"allowed {args.reason}")
    return 0


def cmd_block_unknown(args: argparse.Namespace) -> int:
    """Choose whether unknown wake reasons are treated as machine wakes."""
    state = load_state(args.state)
    state["block_unknown"] = args.enabled
    save_state(args.state, state)
    print(f"block_unknown={args.enabled}")
    return 0


def cmd_enable(args: argparse.Namespace) -> int:
    """Enable or disable the guard."""
    state = load_state(args.state)
    state["enabled"] = args.enabled
    save_state(args.state, state)
    print(f"enabled={args.enabled}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Sleep the screen when Android wakes it without the user."
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=DEFAULT_STATE,
        help="state file (default: %(default)s)",
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=DEFAULT_LOG,
        help="JSONL wake history (default: %(default)s)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="classify the newest wake")
    check.add_argument(
        "--lookback",
        type=int,
        default=DEFAULT_LOOKBACK_SECONDS,
        help="seconds of system log to search (default: %(default)s)",
    )
    check.add_argument("--shell", help="shell prefix, e.g. 'rish -c'")
    check.add_argument("--shell-timeout", type=float, default=15.0)
    check.add_argument(
        "--notice-cooldown",
        type=float,
        default=DEFAULT_NOTICE_COOLDOWN_SECONDS,
        help="seconds between blocked notifications (default: %(default)s)",
    )
    check.add_argument(
        "--dry-run",
        action="store_true",
        help="report the classification without sleeping the screen",
    )
    check.add_argument(
        "--report",
        action="store_true",
        help="also print allowed user wakes (for testing)",
    )
    check.add_argument("--input", type=Path, help=argparse.SUPPRESS)
    check.add_argument("--now", type=float, help=argparse.SUPPRESS)
    check.set_defaults(func=cmd_check)

    history = subparsers.add_parser("history", help="show recent wake records")
    history.add_argument("count", nargs="?", type=int, default=20)
    history.set_defaults(func=cmd_history)

    stats = subparsers.add_parser(
        "stats", help="count non-user wakes by week and reason"
    )
    stats.add_argument(
        "--weeks",
        type=int,
        default=0,
        help="most recent weeks to show, 0 for all (default: %(default)s)",
    )
    stats.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_STATS_LIMIT,
        help="wake rows per week, 0 for all (default: %(default)s)",
    )
    stats.add_argument(
        "--json", action="store_true", help="print the counts as JSON"
    )
    stats.set_defaults(func=cmd_stats)

    classify_cmd = subparsers.add_parser(
        "classify", help="classify a wake line from stdin"
    )
    classify_cmd.add_argument(
        "--stdin",
        action="store_true",
        help="read the logcat line from standard input",
    )
    classify_cmd.add_argument(
        "--local",
        action="store_true",
        help="read the system log with Termux's own READ_LOGS grant",
    )
    classify_cmd.add_argument(
        "--lookback",
        type=int,
        default=DEFAULT_LOOKBACK_SECONDS,
        help="seconds of system log to search (default: %(default)s)",
    )
    classify_cmd.add_argument("--shell", help="shell prefix, e.g. 'rish -c'")
    classify_cmd.add_argument("--shell-timeout", type=float, default=15.0)
    classify_cmd.add_argument("--input", type=Path, help=argparse.SUPPRESS)
    classify_cmd.add_argument("--report", action="store_true")
    classify_cmd.add_argument(
        "--record-only",
        action="store_true",
        help="log the classification but leave the screen alone",
    )
    classify_cmd.add_argument("--now", type=float, help=argparse.SUPPRESS)
    classify_cmd.set_defaults(func=cmd_classify)

    sleep_cmd = subparsers.add_parser(
        "sleep", help="sleep the screen through rish"
    )
    sleep_cmd.add_argument("--shell", help="shell prefix, e.g. 'rish -c'")
    sleep_cmd.add_argument("--shell-timeout", type=float, default=10.0)
    sleep_cmd.set_defaults(func=cmd_sleep)

    status = subparsers.add_parser("status", help="show effective guard rules")
    status.set_defaults(func=cmd_status)

    allow_reason = subparsers.add_parser(
        "allow-reason", help="treat a wake reason as user-initiated"
    )
    allow_reason.add_argument("reason")
    allow_reason.set_defaults(func=cmd_allow_reason)

    block_unknown = subparsers.add_parser(
        "block-unknown", help="treat unknown wake reasons as machine wakes"
    )
    block_unknown.add_argument("enabled", type=lambda value: value == "true")
    block_unknown.set_defaults(func=cmd_block_unknown)

    enable = subparsers.add_parser("enable", help="turn the guard on or off")
    enable.add_argument("enabled", type=lambda value: value == "true")
    enable.set_defaults(func=cmd_enable)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    level = logging.WARNING
    if args.verbose == 1:
        level = logging.INFO
    elif args.verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
