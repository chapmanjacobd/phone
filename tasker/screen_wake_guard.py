#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL

"""Record why Android woke the screen, and let Tasker turn it back off.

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
reads the newest line, allows the user reasons and alarm intents, and prints a
block decision for machine wakes.

The helper runs from Tasker on the Display On event and prints at most one
Tasker-friendly line::

    block|WAKE_REASON_PLUGGED_IN|android.server.power:PLUGGED:true
    would-block|WAKE_REASON_PLUGGED_IN|android.server.power:PLUGGED:true
    error|android|logcat|logcat is unavailable (is Termux READ_LOGS granted?)

The tracked Tasker task runs ``classify --local --record-only``, which logs
each machine wake as ``would-block`` and leaves the screen on. Remove
``--record-only`` to let Tasker's ``Turn Off`` action sleep machine wakes.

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
import math
import re
import sys
import time
from collections import Counter, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import tasker_common
from tasker_common import (
    StateError,
    clip,
    configure_logging,
    event_field,
    read_state,
    save_state,
    state_lock,
)

LOGGER = logging.getLogger("screen_wake_guard")

STATE_VERSION = 2
DEFAULT_STATE = Path.home() / ".local/state/tasker/wake-guard.json"
DEFAULT_LOG = Path.home() / ".local/state/tasker/wake-reasons.jsonl"
DEFAULT_LOOKBACK_SECONDS = 30
DEFAULT_ERROR_REPEAT_SECONDS = 60 * 60.0
DEFAULT_RATE_NOTICE_SECONDS = 5 * 60.0
DEFAULT_MAX_SCREEN_OFFS = 5
DEFAULT_SCREEN_OFF_WINDOW_SECONDS = 60.0
DEFAULT_STATS_LIMIT = 10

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
        "last_error_at": None,
        "last_rate_notice": None,
    }


def _optional_time(value: object) -> float | None:
    """Return a stored timestamp, treating the old ``0.0`` sentinel as never."""
    number = float(value) if isinstance(value, (int, float)) else None
    return number if number is not None and number > 0 else None


def _boolean(value: object, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def load_state(path: Path) -> dict[str, object]:
    """Load the guard state, tolerating a missing or partial document."""
    defaults = new_state()
    loaded = read_state(
        path,
        defaults,
        logger=LOGGER,
        max_version=STATE_VERSION,
    )
    state = {key: loaded.get(key, default) for key, default in defaults.items()}
    state["version"] = STATE_VERSION
    state["enabled"] = _boolean(state.get("enabled"), True)
    state["block_unknown"] = _boolean(state.get("block_unknown"), True)
    reasons = state.get("allow_reasons")
    state["allow_reasons"] = (
        [str(value) for value in reasons if isinstance(value, str)]
        if isinstance(reasons, list)
        else []
    )
    times = state.get("screen_off_times")
    state["screen_off_times"] = (
        [
            float(value)
            for value in times
            if isinstance(value, (int, float)) and math.isfinite(float(value))
        ]
        if isinstance(times, list)
        else []
    )
    state["last_error_at"] = _optional_time(state.get("last_error_at"))
    state["last_rate_notice"] = _optional_time(state.get("last_rate_notice"))
    state.pop("last_notice_at", None)
    state.pop("rish_retry_at", None)
    return state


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
        block_unknown=_boolean(state.get("block_unknown"), True),
        enabled=_boolean(state.get("enabled"), True),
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


def read_records(path: Path):
    """Yield records from the JSONL wake log, skipping malformed lines.

    The log is unbounded, so it is streamed instead of being loaded whole.
    """
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                LOGGER.warning("ignoring malformed line %d in %s", number, path)
                continue
            if isinstance(record, dict):
                yield record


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


def format_reason(reason: str) -> str:
    """Drop the ``WAKE_REASON_`` prefix for compact notifications.

    Examples
    --------
    >>> format_reason("WAKE_REASON_PLUGGED_IN")
    'PLUGGED_IN'
    """
    return reason.removeprefix("WAKE_REASON_")


def collect(
    script: str,
    *,
    shell: str | None = None,
    timeout: float = 15.0,
    marker: str = "",
    error_marker: str = "",
) -> tuple[str, str]:
    """Run a collector script and treat an empty successful read as valid."""
    return tasker_common.collect(
        script,
        shell=shell,
        timeout=timeout,
        marker=marker,
        error_marker=error_marker,
        missing_hint="no logcat data (is Termux READ_LOGS granted?)",
        no_output_hint="no output from logcat",
        empty_success=True,
    )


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
        "| grep -iE 'Waking up from|WakeUpreason|PowerManagerService|"
        "PowerManagerServiceImpl|Wakefulness|Dozing' | tail -40 || true"
    )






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
    values = [value for value in values if cutoff <= value <= now]
    if len(values) >= limit:
        state["screen_off_times"] = values
        return False
    values.append(now)
    state["screen_off_times"] = values
    return True








def cmd_history(args: argparse.Namespace) -> int:
    """Print the most recent wake records."""
    if not args.log.exists() or args.count <= 0:
        return 0
    with args.log.open(encoding="utf-8") as handle:
        recent = deque(handle, maxlen=args.count)
    for line in recent:
        print(line.rstrip("\n"))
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


def _append_log(path: Path, record: dict[str, object]) -> bool:
    """Append a wake record, reporting a write failure without crashing."""
    try:
        append_log(path, record)
    except OSError as error:
        print(f"error|android|log|{event_field(error)}")
        return False
    return True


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
        for attempt in range(2):
            text, diagnostic = collect(
                collection_script(args.lookback),
                shell=args.shell,
                timeout=args.shell_timeout,
                marker="##WAKE",
                error_marker="##LOGCAT_ERROR",
            )
            if parse_wake(text) is not None or attempt == 1:
                break
            if args.retry_delay > 0:
                time.sleep(args.retry_delay)
    elif args.input:
        text = Path(args.input).read_text(encoding="utf-8")
    else:
        text = ""
    wake = parse_wake(text)
    kind = classify(wake, config)
    reason = wake.reason if wake else "unreadable"
    details = clip(wake.details if wake else "", 512)
    diagnostic = clip(diagnostic, 4096)
    log_tail = ""
    if wake is None:
        log_tail = clip(text.strip(), 4096)
        if not log_tail or log_tail == "##WAKE":
            log_tail = f"no power/wake/screen line in {args.lookback}s of logcat"

    with state_lock(args.state):
        state = load_state(args.state)
        config = guard_config(state)
        if not config.enabled:
            return 0
        source = (
            "stdin"
            if args.stdin
            else "local"
            if args.local
            else "input"
            if args.input
            else "none"
        )
        record: dict[str, object] = {
            "at": now,
            "reason": reason,
            "details": details,
            "kind": kind,
            "action": "allowed",
            "source": source,
        }
        if args.local:
            record["lookback"] = args.lookback
        if kind in ("machine", "application"):
            if args.record_only:
                record["action"] = "would-block"
                if not _append_log(args.log, record):
                    return 1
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
                if not _append_log(args.log, record):
                    return 1
                last_rate = _optional_time(state.get("last_rate_notice"))
                if (
                    last_rate is not None
                    and 0 <= now - last_rate < DEFAULT_RATE_NOTICE_SECONDS
                ):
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
            if not _append_log(args.log, record):
                return 1
            save_state(args.state, state)
            print(
                f"block|{event_field(format_reason(reason))}|{event_field(details)}"
            )
            return 0
        if kind == "unreadable":
            record["action"] = "failed-open"
            record["diagnostic"] = diagnostic
            record["log_tail"] = log_tail
            if not _append_log(args.log, record):
                return 1
            last_error = _optional_time(state.get("last_error_at"))
            if (
                last_error is not None
                and 0 <= now - last_error < DEFAULT_ERROR_REPEAT_SECONDS
            ):
                if args.local:
                    save_state(args.state, state)
                return 0
            state["last_error_at"] = now
            save_state(args.state, state)
            message = diagnostic or "wake reason unavailable"
            print(f"error|android|logcat|{event_field(message)}")
            return 0
        if not _append_log(args.log, record):
            return 1
        if args.report:
            print(
                f"allow|{kind}|{event_field(format_reason(reason))}|"
                f"{event_field(details)}"
            )
        if args.local:
            save_state(args.state, state)
        return 0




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
        "last_error_at": state["last_error_at"],
        "last_rate_notice": state["last_rate_notice"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def cmd_allow_reason(args: argparse.Namespace) -> int:
    """Allow an additional WAKE_REASON."""
    with state_lock(args.state):
        state = load_state(args.state)
        stored = state.get("allow_reasons")
        values = (
            {str(value) for value in stored} if isinstance(stored, list) else set()
        )
        values.add(args.reason)
        state["allow_reasons"] = sorted(values)
        save_state(args.state, state)
    print(f"allowed {args.reason}")
    return 0


def cmd_block_unknown(args: argparse.Namespace) -> int:
    """Choose whether unknown wake reasons are treated as machine wakes."""
    with state_lock(args.state):
        state = load_state(args.state)
        state["block_unknown"] = args.enabled
        save_state(args.state, state)
    print(f"block_unknown={args.enabled}")
    return 0


def cmd_enable(args: argparse.Namespace) -> int:
    """Enable or disable the guard."""
    with state_lock(args.state):
        state = load_state(args.state)
        state["enabled"] = args.enabled
        save_state(args.state, state)
    print(f"enabled={args.enabled}")
    return 0


def finite_float(value: str) -> float:
    """Return a finite float for argparse."""
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from error
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("must be finite")
    return number


def nonnegative_float(value: str) -> float:
    """Return a non-negative finite float for argparse."""
    number = finite_float(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return number


def nonnegative_int(value: str) -> int:
    """Return a non-negative integer for argparse."""
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from error
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return number


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Classify why Android woke the screen without the user."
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

    history = subparsers.add_parser("history", help="show recent wake records")
    history.add_argument("count", nargs="?", type=nonnegative_int, default=20)
    history.set_defaults(func=cmd_history)

    stats = subparsers.add_parser(
        "stats", help="count non-user wakes by week and reason"
    )
    stats.add_argument(
        "--weeks",
        type=nonnegative_int,
        default=0,
        help="most recent weeks to show, 0 for all (default: %(default)s)",
    )
    stats.add_argument(
        "--limit",
        type=nonnegative_int,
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
        type=nonnegative_int,
        default=DEFAULT_LOOKBACK_SECONDS,
        help="seconds of system log to search (default: %(default)s)",
    )
    classify_cmd.add_argument(
        "--retry-delay",
        type=nonnegative_float,
        default=1.0,
        help="seconds to wait before retrying a local read with no wake line "
        "(default: %(default)s)",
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
    classify_cmd.add_argument("--now", type=finite_float, help=argparse.SUPPRESS)
    classify_cmd.set_defaults(func=cmd_classify)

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
    configure_logging(args)
    try:
        return int(args.func(args))
    except StateError as error:
        print(f"error|state|{event_field(error)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
