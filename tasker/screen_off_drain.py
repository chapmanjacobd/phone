#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)

"""Close apps that keep draining the battery while the screen is off.

Android and HyperOS already keep per-UID power estimates in batterystats. The
``--usage`` dump exposes those estimates broken down by state, including the
``(on battery, screen off/doze)`` line. This helper reads that line, compares it
with a snapshot taken when the screen turned off, and force-stops third-party
apps that added more than a configurable number of mAh since then.

Each check compares the current estimates with the previous check and then
moves the baseline forward, so every window only sees recent drain. The
reported duration is the interval the delta actually covers. A check is only
run once the baseline is at least ``min_idle_seconds`` old and
``min_window_seconds`` have passed since the last one.

Each check that runs is appended to ``screen-off-drain.jsonl`` next to the
state file, so the ``history`` command can show whether the helper ever finds
or stops anything. The record lists every third-party app in the sample with
its screen-off estimate, the delta since the previous check, whether it was
protected, and the action taken (``killed``, ``would-kill``, ``deferred``,
``below-threshold``, ``protected``, ``new``, or ``kill-failed``).

The helper is meant to be called from Tasker. It prints zero or more
Tasker-friendly lines and exits quietly when there is nothing to do::

    killed|com.example.app|screen-off|12.4 mAh in 31m
    would-kill|com.example.app|screen-off|12.4 mAh in 31m
    would-kill|com.example.app|screen-off|12.4 mAh cumulative
    error|android|collector|rish is not running

``--force`` is a dry-run diagnostic: it skips the timing guards and has no
baseline to compare against, so it prints the phone's cumulative estimate and
labels it ``cumulative``. The command line refuses ``--force`` without
``--dry-run``.

Only packages listed by ``pm list packages -3`` are considered, so system apps
are never stopped. Termux, Tasker, BasicSync, Tailscale, and any package with
an active media player are protected by default. The allowlist lives in
``~/.local/state/tasker/screen-off-drain.json``.

Examples
--------
>>> parse_wakefulness("  mWakefulness=Asleep\\n")
'Asleep'
>>> parse_charging("  AC powered: false\\n  USB powered: true\\n")
True
>>> uid_number("u0a450")
10450
>>> parse_screen_off_mah("(on battery, screen off/doze) cpu=12.5 (1h) wakelock=0.5 (2m)")
13.0
>>> active_media_uids("  AudioPlaybackConfiguration piid:1 u/pid:10450/9 state:started usage=USAGE_MEDIA")
{10450}
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import shlex
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import tasker_common
from tasker_common import (
    StateError,
    configure_logging,
    event_field,
    read_state,
    run_script,
    save_state,
    state_lock,
)

LOGGER = logging.getLogger("screen_off_drain")

STATE_VERSION = 3
DEFAULT_STATE = Path.home() / ".local/state/tasker/screen-off-drain.json"
DEFAULT_ALLOWLIST = (
    "com.android.deskclock",
    "com.chiller3.basicsync",
    "com.google.android.deskclock",
    "com.miui.clock",
    "com.tailscale.ipn",
    "moe.shizuku.privileged.api",
    "net.dinglisch.android.tasker",
    "net.dinglisch.android.taskerm",
)
ALWAYS_IGNORE_PREFIXES = ("com.termux",)
DEFAULT_MIN_IDLE_SECONDS = 30 * 60.0
DEFAULT_MIN_WINDOW_SECONDS = 30 * 60.0
DEFAULT_MIN_MAH = 5.0
DEFAULT_MAX_KILLS = 3
DEFAULT_RECONCILE_SECONDS = 60.0
DEFAULT_ERROR_REPEAT_SECONDS = 60 * 60.0
DEFAULT_RISH_RETRY_SECONDS = 30 * 60.0

_WAKE_RE = re.compile(r"mWakefulness=(\w+)")
_SLEEP_AGO_RE = re.compile(r"mLastSleepTime=.*?\((\d+) ms ago\)")
_POWER_RE = re.compile(
    r"^[ \t]*(?:AC|USB|Wireless|Dock) powered:\s*(true|false)\s*$", re.MULTILINE
)
_UID_HEAD_RE = re.compile(r"UID ([^:]+):")
_MEDIA_UID_RE = re.compile(r"u/pid:(\d+)/\d+")
_MEDIA_USAGE_RE = re.compile(r"usage=(USAGE_[A-Z_]+)")
_MEDIA_STATE_RE = re.compile(r"state:([a-z]+)")
_PACKAGE_RE = re.compile(r"package:(\S+) uid:(\d+)")
_SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_TOP_LEVEL_MAH_RE = re.compile(r"(?<![:\w])([a-z_]+)=([0-9]+(?:\.[0-9]+)?)")
_SECTION_RE = re.compile(r"^##(?P<name>[A-Z]+)$", re.MULTILINE)
# Only sum the top-level power categories Android documents for the state line.
# An unknown "key=number" field would otherwise inflate the estimate and cause
# a false force-stop.
_MAH_KEYS = frozenset(
    {
        "audio",
        "bluetooth",
        "camera",
        "cpu",
        "flashlight",
        "gnss",
        "mobile_radio",
        "radio",
        "sensors",
        "video",
        "wakelock",
        "wifi",
    }
)
_MEDIA_USAGES = {
    "USAGE_MEDIA",
    "USAGE_GAME",
    "USAGE_VOICE_COMMUNICATION",
    "USAGE_ASSISTANT",
}


@dataclass(frozen=True)
class Configuration:
    """Decisions that decide when an app has drained enough to close."""

    min_idle_seconds: float = DEFAULT_MIN_IDLE_SECONDS
    min_window_seconds: float = DEFAULT_MIN_WINDOW_SECONDS
    min_mah: float = DEFAULT_MIN_MAH
    max_kills: int = DEFAULT_MAX_KILLS
    reconcile_seconds: float = DEFAULT_RECONCILE_SECONDS


@dataclass(frozen=True)
class Observation:
    """One power/usage sample taken from the phone."""

    screen_off_seconds: float | None
    charging: bool | None
    usage: dict[int, float]
    packages: dict[int, str]
    media_uids: set[int]
    sampled: bool = True


@dataclass(frozen=True)
class AppDrain:
    """One third-party app in a check, including the action it received."""

    package: str
    total_mah: float
    delta_mah: float | None
    protected: bool
    action: str

    def as_record(self) -> dict[str, object]:
        """Return the JSONL representation of this app."""
        return {
            "action": self.action,
            "delta_mah": self.delta_mah,
            "package": self.package,
            "protected": self.protected,
            "total_mah": self.total_mah,
        }


@dataclass(frozen=True)
class CheckResult:
    """The events printed for a check and the per-app details behind them."""

    events: tuple[str, ...]
    apps: tuple[AppDrain, ...]


def parse_sections(text: str) -> dict[str, str]:
    """Split sectioned collector output into a name-to-text mapping.

    Examples
    --------
    >>> parse_sections("##POWER\\nawake\\n##PKGS\\npackage:a uid:1\\n")
    {'POWER': 'awake\\n', 'PKGS': 'package:a uid:1\\n'}
    """
    matches = list(_SECTION_RE.finditer(text))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group("name")] = text[match.end() : end].lstrip("\n")
    return sections


def parse_wakefulness(text: str) -> str | None:
    """Return the ``mWakefulness`` value from ``dumpsys power``.

    Examples
    --------
    >>> parse_wakefulness("mWakefulness=Dozing")
    'Dozing'
    >>> parse_wakefulness("no power state") is None
    True
    """
    match = _WAKE_RE.search(text)
    return match.group(1) if match else None


def parse_screen_off_seconds(text: str) -> float | None:
    """Return how long the display has been off, from ``dumpsys power``.

    Examples
    --------
    >>> parse_screen_off_seconds("mLastSleepTime=1 (1830000 ms ago)")
    1830.0
    >>> parse_screen_off_seconds("mWakefulness=Awake") is None
    True
    """
    match = _SLEEP_AGO_RE.search(text)
    return int(match.group(1)) / 1000.0 if match else None


def parse_charging(text: str) -> bool | None:
    """Return whether any charger is connected, or None when unreadable.

    Battery protection can stop current at 80% while the charger stays
    connected, so the powered flags are more reliable than ``status``. An
    empty or truncated dump must not look like an unplugged phone. A single
    ``true`` flag is still definitive; only an all-false dump needs the full
    flag set to rule out a truncated read.

    Examples
    --------
    >>> parse_charging("AC powered: false\\nUSB powered: false")
    False
    >>> parse_charging("AC powered: false\\nWireless powered: true")
    True
    >>> parse_charging("AC powered: true") is True
    True
    >>> parse_charging("AC powered: false") is None
    True
    >>> parse_charging("") is None
    True
    """
    values = _POWER_RE.findall(text)
    if any(value == "true" for value in values):
        return True
    return False if len(values) >= 2 else None


def uid_number(value: str) -> int | None:
    """Convert a batterystats UID label to an Android UID.

    ``u0a450`` is user 0, app id 450, which is UID 10450. Work-profile and
    isolated labels are ignored because ``pm list packages -3`` does not
    describe them.

    Examples
    --------
    >>> uid_number("1000")
    1000
    >>> uid_number("u0a201")
    10201
    >>> uid_number("u0i5") is None
    True
    """
    if value.isdigit():
        return int(value)
    match = re.fullmatch(r"u0a(\d+)", value)
    return 10000 + int(match.group(1)) if match else None


def parse_screen_off_mah(text: str) -> float:
    """Sum the documented top-level power categories on a state line.

    Sub-categories such as ``cpu:bg=`` are ignored so they are not counted
    twice, and unknown fields are ignored so a new vendor metric cannot inflate
    the estimate. The result is the same mAh estimate the battery settings page
    shows.

    Examples
    --------
    >>> parse_screen_off_mah("(on battery, screen off/doze) cpu=2.5 cpu:bg=1 wakelock=0.5")
    3.0
    >>> parse_screen_off_mah("(on battery, screen off/doze) sensors=1.25")
    1.25
    >>> parse_screen_off_mah("(on battery, screen off/doze) cpu=1 mystery=99")
    1.0
    """
    return round(
        sum(
            float(value)
            for key, value in _TOP_LEVEL_MAH_RE.findall(text)
            if key in _MAH_KEYS
        ),
        3,
    )


def parse_usage(text: str) -> dict[int, float]:
    """Return screen-off mAh per UID from ``dumpsys batterystats --usage``.

    Examples
    --------
    >>> sample = '''    UID u0a1: 5 bg: 5
    ...       (on battery, screen off/doze) cpu=2.5 wakelock=0.5
    ...     UID 1000: 7
    ...       (on battery, screen on) cpu=9
    ...       (on battery, screen off/doze) cpu=1
    ...     UID u0a2: 3
    ...       (not on battery, screen off/doze) cpu=4
    ... '''
    >>> parse_usage(sample)
    {10001: 3.0, 1000: 1.0}
    """
    usage: dict[int, float] = {}
    blocks = re.split(r"(?m)^[ \t]+UID ", text)
    for block in blocks[1:]:
        head = _UID_HEAD_RE.match("UID " + block)
        if head is None:
            continue
        uid = uid_number(head.group(1).strip())
        if uid is None:
            continue
        state = re.search(
            r"\(on battery, screen off(?:/doze)?\)(.*?)(?=\n\s*\(|\n\s*UID |\Z)",
            block,
            re.DOTALL,
        )
        if state is None:
            continue
        usage[uid] = parse_screen_off_mah(state.group(0))
    return usage


def parse_packages(text: str) -> dict[int, str]:
    """Return UID-to-package for third-party packages.

    Examples
    --------
    >>> parse_packages("package:com.foo uid:10450\\npackage:com.bar uid:10451")
    {10450: 'com.foo', 10451: 'com.bar'}
    >>> parse_packages("package:com.foo") == {}
    True
    """
    return {
        int(uid): package for package, uid in _PACKAGE_RE.findall(text.strip())
    }


def active_media_uids(text: str) -> set[int]:
    """Return UIDs with an active media or call playback.

    ``dumpsys audio`` lists the current players before its event log. A player
    in a paused or idle state is not protected, and sound effects are ignored.

    Examples
    --------
    >>> active_media_uids(
    ...     "  AudioPlaybackConfiguration piid:1 u/pid:10450/9 state:started usage=USAGE_MEDIA"
    ... )
    {10450}
    >>> active_media_uids(
    ...     "  AudioPlaybackConfiguration piid:1 u/pid:10450/9 state:idle usage=USAGE_MEDIA"
    ... )
    set()
    """
    uids: set[int] = set()
    for line in text.splitlines():
        if "AudioPlaybackConfiguration" not in line:
            continue
        state = _MEDIA_STATE_RE.search(line)
        usage = _MEDIA_USAGE_RE.search(line)
        uid = _MEDIA_UID_RE.search(line)
        if state is None or usage is None or uid is None:
            continue
        if state.group(1) == "started" and usage.group(1) in _MEDIA_USAGES:
            uids.add(int(uid.group(1)))
    return uids


def seconds(value: object) -> float | None:
    """Return *value* as seconds when it is a number."""
    return float(value) if isinstance(value, (int, float)) else None


def new_state() -> dict[str, object]:
    """Return an empty state document."""
    return {
        "version": STATE_VERSION,
        "allowlist": [],
        "sleep_started_at": None,
        "baseline_at": None,
        "baseline": {},
        "last_check_at": None,
        "last_error_at": None,
        "rish_retry_at": None,
    }


def _optional_time(value: object) -> float | None:
    """Return a stored timestamp, treating the old ``0.0`` sentinel as never."""
    number = seconds(value)
    return number if number is not None and number > 0 else None


def load_state(path: Path) -> dict[str, object]:
    """Load the state file, tolerating a missing, partial, or older document."""
    defaults = new_state()
    loaded = read_state(
        path,
        defaults,
        logger=LOGGER,
        max_version=STATE_VERSION,
    )
    state = {key: loaded.get(key, default) for key, default in defaults.items()}
    state["version"] = STATE_VERSION
    allow_values = state.get("allowlist")
    state["allowlist"] = (
        [
            value
            for value in allow_values
            if isinstance(value, str) and _SAFE_PACKAGE_RE.match(value)
        ]
        if isinstance(allow_values, list)
        else []
    )
    baseline_values = state.get("baseline")
    if not isinstance(baseline_values, dict):
        baseline_values = {}
    state["baseline"] = {
        str(package): float(mah)
        for package, mah in baseline_values.items()
        if isinstance(mah, (int, float)) and math.isfinite(float(mah))
    }
    for key in (
        "sleep_started_at",
        "baseline_at",
        "last_check_at",
        "last_error_at",
        "rish_retry_at",
    ):
        state[key] = _optional_time(state.get(key))
    return state


def log_path(state_path: Path) -> Path:
    """Return the JSONL check history that belongs to a state file."""
    return state_path.with_suffix(".jsonl")


def append_log(path: Path, record: dict[str, object]) -> None:
    """Append one JSON record to the check history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True) + "\n"
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        path.chmod(0o600)
    except OSError as error:
        LOGGER.warning("could not append to %s: %s", path, error)


def check_record(
    state: dict[str, object],
    observation: Observation,
    result: CheckResult,
    *,
    now: float,
    previous_check: float | None,
    dry_run: bool,
    force: bool,
) -> dict[str, object]:
    """Describe one executed check for the history file."""
    window_start = (
        previous_check
        if previous_check is not None
        else _optional_time(state.get("baseline_at"))
    )
    return {
        "apps": [app.as_record() for app in result.apps],
        "at": now,
        "charging": observation.charging,
        "dry_run": dry_run,
        "events": list(result.events),
        "force": force,
        "screen_off_seconds": observation.screen_off_seconds,
        "window_seconds": (
            None if force or window_start is None else round(now - window_start, 1)
        ),
    }


def allowlist(state: dict[str, object]) -> set[str]:
    """Return the packages that must never be stopped.

    The built-in entries are always included so an older state file cannot
    accidentally leave Termux or the clock unprotected.
    """
    values = state.get("allowlist")
    stored = (
        {str(value) for value in values if isinstance(value, str)}
        if isinstance(values, list)
        else set()
    )
    return set(DEFAULT_ALLOWLIST) | stored


def is_protected(package: str, protected: set[str]) -> bool:
    """Return whether *package* is always left alone.

    Examples
    --------
    >>> is_protected("com.termux.api", set())
    True
    >>> is_protected("com.example.app", {"com.example.app"})
    True
    >>> is_protected("com.example.app", set())
    False
    """
    return package in protected or package.startswith(ALWAYS_IGNORE_PREFIXES)


def current_mah(
    usage: dict[int, float],
    packages: dict[int, str],
) -> dict[str, float]:
    """Aggregate screen-off mAh by package, dropping unmapped UIDs."""
    result: dict[str, float] = {}
    for uid, mah in usage.items():
        package = packages.get(uid)
        if package:
            result[package] = round(result.get(package, 0.0) + mah, 3)
    return result


def format_duration(seconds: float) -> str:
    """Format a duration compactly for a notification.

    Examples
    --------
    >>> format_duration(31 * 60)
    '31m'
    >>> format_duration(3725)
    '1h02m'
    """
    total = max(0, int(seconds))
    minutes, _ = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def error_event(state: dict[str, object], now: float, message: str) -> str | None:
    """Return a rate-limited collector error event."""
    last = _optional_time(state.get("last_error_at"))
    if last is not None and 0 <= now - last < DEFAULT_ERROR_REPEAT_SECONDS:
        return None
    state["last_error_at"] = now
    return f"error|android|collector|{event_field(message)}"


def reset_window(state: dict[str, object]) -> None:
    """Forget the current screen-off window and its baseline."""
    state["sleep_started_at"] = None
    state["baseline_at"] = None
    state["baseline"] = {}
    state["last_check_at"] = None


def observation_is_idle(observation: Observation) -> bool:
    """Return whether the screen is off and the charger is known disconnected."""
    return observation.screen_off_seconds is not None and observation.charging is False


def window_needs_arming(
    state: dict[str, object],
    observation: Observation,
    *,
    now: float,
    config: Configuration,
) -> bool:
    """Return whether a new screen-off window must start at this poll.

    The inferred screen-off start is compared with the phone's own screen-off
    counter, which catches a screen cycle that happened between two polls.
    """
    started = seconds(state.get("sleep_started_at"))
    screen_off = observation.screen_off_seconds
    if started is None or screen_off is None:
        return True
    if now < started:
        return True
    return abs((now - started) - screen_off) > config.reconcile_seconds


def window_elapsed(state: dict[str, object], now: float) -> float | None:
    """Return how long ago the baseline was recorded, if it was."""
    started = seconds(state.get("baseline_at"))
    return None if started is None else now - started


def window_is_due(
    state: dict[str, object], *, now: float, config: Configuration
) -> bool:
    """Return whether the baseline is old enough and no recent check ran."""
    elapsed = window_elapsed(state, now)
    if elapsed is None or elapsed < 0 or elapsed < config.min_idle_seconds:
        return False
    last_check = seconds(state.get("last_check_at"))
    recent = (
        last_check is not None
        and (now < last_check or now - last_check < config.min_window_seconds)
    )
    return not recent


def needs_usage_sample(
    state: dict[str, object],
    observation: Observation,
    *,
    now: float,
    config: Configuration,
) -> bool:
    """Return whether the expensive usage dump can lead to an action.

    The cheap poll only reads power and charger state. This decides whether
    paying for ``dumpsys batterystats --usage`` is worthwhile on this tick.
    """
    if not observation_is_idle(observation):
        return False
    if window_needs_arming(state, observation, now=now, config=config):
        return True
    return window_is_due(state, now=now, config=config)


def arm_window(
    state: dict[str, object], observation: Observation, *, now: float
) -> None:
    """Start a window and record its baseline at this poll."""
    state["sleep_started_at"] = now - (observation.screen_off_seconds or 0.0)
    state["baseline_at"] = now
    state["baseline"] = current_mah(observation.usage, observation.packages)
    state["last_check_at"] = None
    LOGGER.debug("armed a new screen-off window at %.0f", now)


def format_delta(
    delta: float,
    baseline: dict[str, object],
    window_start: float | None,
    now: float,
) -> str:
    """Describe a delta together with the interval it actually covers.

    A force run without a baseline diffs against the phone's cumulative
    counters, which start at the last battery stats reset, so no interval can
    be claimed for it.
    """
    if not baseline or window_start is None:
        return f"{delta:.1f} mAh cumulative"
    return f"{delta:.1f} mAh in {format_duration(now - window_start)}"


def decide(
    state: dict[str, object],
    observation: Observation,
    *,
    now: float,
    config: Configuration,
    killer: Callable[[str], tuple[bool, str]],
    force: bool = False,
    dry_run: bool = False,
) -> CheckResult:
    """Update tracking state and return events and app details for this poll.

    Without *force*, the helper only acts while the screen has been off and the
    charger disconnected for at least ``min_idle_seconds``. The first poll of
    that window records the baseline; each later check compares the current
    estimates with the previous check and then moves the baseline forward, so
    every window only sees recent drain.

    *force* is a diagnostic that skips the timing guards. The command line only
    allows it with ``--dry-run`` because there is no window to measure.
    """
    if not observation_is_idle(observation) and not force:
        reset_window(state)
        return CheckResult((), ())

    if observation.sampled and (not observation.usage or not observation.packages):
        message = error_event(state, now, "incomplete battery usage data")
        return CheckResult((message,) if message else (), ())

    protected = allowlist(state) | {
        observation.packages[uid]
        for uid in observation.media_uids
        if uid in observation.packages
    }
    current = current_mah(observation.usage, observation.packages)
    baseline_value = state.get("baseline")
    baseline = (
        {
            str(package): float(mah)
            for package, mah in baseline_value.items()
            if isinstance(mah, (int, float))
        }
        if isinstance(baseline_value, dict)
        else {}
    )
    last_check = seconds(state.get("last_check_at"))

    if not force:
        if window_needs_arming(state, observation, now=now, config=config):
            arm_window(state, observation, now=now)
            return CheckResult((), ())
        if not window_is_due(state, now=now, config=config):
            return CheckResult((), ())
        if baseline and (
            sum(current.values()) + config.min_mah < sum(baseline.values())
        ):
            # batterystats was reset, or the UID map changed under us. Treat
            # this poll as a fresh baseline instead of reporting negative or
            # inflated deltas.
            LOGGER.info("battery counters went backwards; re-arming the window")
            arm_window(state, observation, now=now)
            return CheckResult((), ())

    window_start = (
        last_check if last_check is not None else seconds(state.get("baseline_at"))
    )
    deltas: dict[str, float | None] = {}
    next_baseline = dict(current)
    for package, mah in current.items():
        if package in baseline:
            delta = mah - baseline[package]
            deltas[package] = round(max(0.0, delta), 3)
        elif force:
            deltas[package] = round(mah, 3)
        else:
            # A package installed during the window has no previous sample.
            # Counting its cumulative estimate as a delta would force-stop it
            # for drain that started before the window.
            LOGGER.debug("new package %s; seeding its baseline", package)
            deltas[package] = None
    candidates = [
        (delta, package)
        for package, delta in deltas.items()
        if delta is not None
        and delta >= config.min_mah
        and not is_protected(package, protected)
    ]
    candidates.sort(reverse=True)
    selected = candidates[: config.max_kills]
    selected_packages = {package for _, package in selected}

    actions: dict[str, str] = {}
    for package, delta in deltas.items():
        if is_protected(package, protected):
            actions[package] = "protected"
        elif delta is None:
            actions[package] = "new"
        elif package in selected_packages:
            continue
        elif delta >= config.min_mah:
            actions[package] = "deferred"
        else:
            actions[package] = "below-threshold"

    events: list[str] = []
    for delta, package in selected:
        detail = format_delta(delta, baseline, window_start, now)
        if dry_run:
            actions[package] = "would-kill"
            events.append(
                f"would-kill|{event_field(package)}|screen-off|{event_field(detail)}"
            )
            continue
        ok, message = killer(package)
        if ok:
            actions[package] = "killed"
            LOGGER.info("stopped %s (%s)", package, detail)
            events.append(
                f"killed|{event_field(package)}|screen-off|{event_field(detail)}"
            )
        else:
            actions[package] = "kill-failed"
            LOGGER.warning("could not stop %s: %s", package, message)
            events.append(
                f"error|{event_field(package)}|kill_failed|{event_field(message)}"
            )
            # Keep the old baseline so the next window retries the app rather
            # than letting a still-draining process escape forever.
            if package in baseline:
                next_baseline[package] = baseline[package]

    if force and dry_run and not events:
        events.append(f"ok|screen-off|no candidate above {config.min_mah:g} mAh")

    state["baseline"] = next_baseline
    state["last_check_at"] = now

    def sort_key(package: str) -> tuple[bool, float, str]:
        delta = deltas[package]
        return (delta is None, -(delta or 0.0), package)

    apps = tuple(
        AppDrain(
            package=package,
            total_mah=current[package],
            delta_mah=deltas[package],
            protected=is_protected(package, protected),
            action=actions[package],
        )
        for package in sorted(current, key=sort_key)
        if current[package] > 0
    )
    return CheckResult(tuple(events), apps)


_DUMPSYS_GUARD = (
    "if ! command -v dumpsys >/dev/null 2>&1; then\n"
    "  echo 'dumpsys is unavailable (is Shizuku running?)' >&2\n"
    "  exit 1\n"
    "fi\n"
)


def state_script() -> str:
    """Return the cheap shell script that reports screen and charger state."""
    return (
        _DUMPSYS_GUARD
        + "echo '##POWER'\n"
        "dumpsys power 2>/dev/null | grep -E 'mWakefulness=|mLastSleepTime=|mLastWakeTime=' || true\n"
        "echo '##BATTERY'\n"
        "dumpsys battery 2>/dev/null || true"
    )


def usage_script() -> str:
    """Return the shell script that collects per-UID battery estimates."""
    return (
        _DUMPSYS_GUARD
        + "echo '##USAGE'\n"
        "dumpsys batterystats --usage 2>/dev/null || true\n"
        "echo '##PLAYERS'\n"
        "if audio=$(dumpsys audio 2>&1); then\n"
        "  if printf '%s\\n' \"$audio\" | grep -q 'players:'; then\n"
        "    printf '%s\\n' \"$audio\" | grep 'AudioPlaybackConfiguration' || true\n"
        "    echo 'PLAYERS_OK'\n"
        "  else\n"
        "    echo 'PLAYERS_ERROR'\n"
        "  fi\n"
        "else\n"
        "  echo 'PLAYERS_ERROR'\n"
        "fi\n"
        "echo '##PKGS'\n"
        "pm list packages -3 -U 2>/dev/null || true"
    )


def shell_prefixes(shell: str | None) -> list[list[str]]:
    """Return shell prefixes to try, preferring rish when it is installed."""
    return tasker_common.shell_prefixes(shell, rish_first=True)


def collect(
    script: str,
    *,
    shell: str | None = None,
    timeout: float = 20.0,
    marker: str = "",
) -> tuple[str, str]:
    """Run a collector script, preferring rish and requiring *marker*."""
    return tasker_common.collect(
        script, shell=shell, timeout=timeout, marker=marker, rish_first=True
    )


def force_stop(
    package: str, *, shell: str | None = None, timeout: float = 10.0
) -> tuple[bool, str]:
    """Force-stop *package* through the Android shell.

    Examples
    --------
    >>> force_stop("com.foo;-id", shell="true")[0]
    False
    """
    if not _SAFE_PACKAGE_RE.match(package):
        return False, f"refusing unsafe package name {package!r}"
    script = f"am force-stop {shlex.quote(package)}"
    for prefix in shell_prefixes(shell):
        try:
            result = run_script(script, prefix, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            LOGGER.warning("%s failed: %s", " ".join(prefix), error)
            continue
        if result.returncode == 0:
            return True, ""
        LOGGER.warning(
            "force-stop %s via %s failed: %s",
            package,
            " ".join(prefix),
            result.stdout.strip(),
        )
    return False, "am force-stop failed"


def observation_from_sections(sections: dict[str, str]) -> Observation:
    """Build an observation from sectioned collector output."""
    power = sections.get("POWER", "")
    battery = sections.get("BATTERY", "")
    wakefulness = parse_wakefulness(power)
    screen_off = (
        parse_screen_off_seconds(power) if wakefulness not in (None, "Awake") else None
    )
    return Observation(
        screen_off_seconds=screen_off,
        charging=parse_charging(battery),
        usage=parse_usage(sections.get("USAGE", "")),
        packages=parse_packages(sections.get("PKGS", "")),
        media_uids=active_media_uids(sections.get("PLAYERS", "")),
    )


def collect_observation(
    args: argparse.Namespace,
    *,
    need_usage: bool,
) -> tuple[Observation | None, str]:
    """Collect state first, then the expensive usage dump only when needed."""
    if args.input:
        text = Path(args.input).read_text(encoding="utf-8")
        sections = parse_sections(text)
        if "PLAYERS_ERROR" in sections.get("PLAYERS", ""):
            return None, "no player state in dumpsys audio"
        observation = observation_from_sections(sections)
        if observation.charging is None:
            return None, "no charger state in dumpsys battery"
        return observation, ""

    state_text, diagnostic = collect(
        state_script(),
        shell=args.shell,
        timeout=args.shell_timeout,
        marker="##POWER",
    )
    if not state_text.strip():
        return None, diagnostic or "no Android shell data"
    sections = parse_sections(state_text)
    wakefulness = parse_wakefulness(sections.get("POWER", ""))
    screen_off = (
        parse_screen_off_seconds(sections.get("POWER", ""))
        if wakefulness not in (None, "Awake")
        else None
    )
    charging = parse_charging(sections.get("BATTERY", ""))
    if charging is None:
        return None, "no charger state in dumpsys battery"
    if not need_usage:
        return (
            Observation(
                screen_off_seconds=screen_off,
                charging=charging,
                usage={},
                packages={},
                media_uids=set(),
                sampled=False,
            ),
            "",
        )

    usage_text, usage_diagnostic = collect(
        usage_script(),
        shell=args.shell,
        timeout=args.shell_timeout,
        marker="##USAGE",
    )
    if not usage_text.strip():
        return None, usage_diagnostic or "no battery usage data"
    sections.update(parse_sections(usage_text))
    if "PLAYERS_ERROR" in sections.get("PLAYERS", ""):
        return None, "no player state in dumpsys audio"
    observation = observation_from_sections(sections)
    if observation.charging is None:
        return None, "no charger state in dumpsys battery"
    if not observation.usage:
        return None, "no per-UID screen-off data in dumpsys batterystats --usage"
    if not observation.packages:
        return None, "pm list packages -3 returned no third-party packages"
    return observation, ""


def rish_allowed(state: dict[str, object], now: float, shell: str | None) -> bool:
    """Return whether this poll should try rish.

    After a failed rish connection (Shizuku blocked by battery optimization,
    for example) the helper falls back to plain ``sh`` for half an hour. That
    fails immediately instead of repeating Shizuku's twelve-second timeout on
    every Tasker tick.
    """
    if shell is not None:
        return True
    retry_at = _optional_time(state.get("rish_retry_at"))
    return retry_at is None or now >= retry_at


def cmd_poll(args: argparse.Namespace) -> int:
    """Run one poll and print events for Tasker."""
    if args.force and not args.dry_run:
        print("error|android|config|--force is diagnostic only; add --dry-run")
        return 2
    now = args.now if args.now is not None else time.time()
    config = Configuration(
        min_idle_seconds=args.min_idle,
        min_window_seconds=args.min_window,
        min_mah=args.min_mah,
        max_kills=args.max_kills,
    )

    history = args.log if args.log is not None else log_path(args.state)

    with state_lock(args.state):
        state = load_state(args.state)
        previous_check = seconds(state.get("last_check_at"))
        if args.shell is None and not rish_allowed(state, now, args.shell):
            args.shell = "sh -c"

        if args.input or args.force:
            observation, diagnostic = collect_observation(args, need_usage=True)
        else:
            observation, diagnostic = collect_observation(args, need_usage=False)
            if observation is not None and needs_usage_sample(
                state, observation, now=now, config=config
            ):
                observation, diagnostic = collect_observation(
                    args, need_usage=True
                )

        if observation is None:
            if args.shell is None and not args.input:
                state["rish_retry_at"] = now + DEFAULT_RISH_RETRY_SECONDS
            message = diagnostic or "no Android shell data"
            event = error_event(state, now, message)
            if not args.dry_run:
                save_state(args.state, state)
            append_log(
                history,
                {
                    "at": now,
                    "dry_run": args.dry_run,
                    "error": message,
                    "events": [],
                    "force": args.force,
                },
            )
            if event:
                print(event)
            return 0

        state["rish_retry_at"] = None

        def killer(package: str) -> tuple[bool, str]:
            if args.dry_run:
                LOGGER.info("dry run: would force-stop %s", package)
                return True, "dry run"
            return force_stop(
                package, shell=args.shell, timeout=args.shell_timeout
            )

        result = decide(
            state,
            observation,
            now=now,
            config=config,
            killer=killer,
            force=args.force,
            dry_run=args.dry_run,
        )
        checked = state.get("last_check_at") == now
        errored = state.get("last_error_at") == now
        if not args.dry_run:
            save_state(args.state, state)
        if checked or errored:
            append_log(
                history,
                check_record(
                    state,
                    observation,
                    result,
                    now=now,
                    previous_check=previous_check,
                    dry_run=args.dry_run,
                    force=args.force,
                ),
            )
    for event in result.events:
        print(event)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Print the most recent drain checks."""
    path = args.log if args.log is not None else log_path(args.state)
    if not path.exists() or args.count <= 0:
        return 0
    with path.open(encoding="utf-8") as handle:
        recent = deque(handle, maxlen=args.count)
    for line in recent:
        print(line.rstrip("\n"))
    return 0


def cmd_ranking(args: argparse.Namespace) -> int:
    """Print current screen-off mAh per third-party package."""
    observation, diagnostic = collect_observation(args, need_usage=True)
    if observation is None:
        print(f"error|android|collector|{event_field(diagnostic)}")
        return 1
    current = current_mah(observation.usage, observation.packages)
    for package, mah in sorted(current.items(), key=lambda item: -item[1]):
        if mah >= args.min_mah:
            print(f"{package}\t{mah:.2f}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Print the saved allowlist, window, and baseline as JSON."""
    state = load_state(args.state)
    summary = {
        "allowlist": sorted(allowlist(state)),
        "sleep_started_at": state["sleep_started_at"],
        "baseline_at": state["baseline_at"],
        "last_check_at": state["last_check_at"],
        "last_error_at": state["last_error_at"],
        "rish_retry_at": state["rish_retry_at"],
        "baseline": state["baseline"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def _valid_package(package: str) -> bool:
    return bool(_SAFE_PACKAGE_RE.match(package))


def cmd_allow(args: argparse.Namespace) -> int:
    """Add a package to the allowlist."""
    if not _valid_package(args.package):
        print(f"error|android|config|invalid package name {args.package!r}")
        return 2
    with state_lock(args.state):
        state = load_state(args.state)
        values = allowlist(state)
        values.add(args.package)
        state["allowlist"] = sorted(values - set(DEFAULT_ALLOWLIST))
        baseline = state["baseline"]
        assert isinstance(baseline, dict)
        baseline.pop(args.package, None)
        save_state(args.state, state)
    print(f"allowlisted {args.package}")
    return 0


def cmd_unallow(args: argparse.Namespace) -> int:
    """Remove a package from the user allowlist."""
    if args.package in DEFAULT_ALLOWLIST:
        print(f"{args.package} is built in and always protected")
        return 1
    if not _valid_package(args.package):
        print(f"error|android|config|invalid package name {args.package!r}")
        return 2
    with state_lock(args.state):
        state = load_state(args.state)
        values = allowlist(state)
        values.discard(args.package)
        state["allowlist"] = sorted(values - set(DEFAULT_ALLOWLIST))
        save_state(args.state, state)
    print(f"removed {args.package} from the allowlist")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    """Forget the current screen-off window and retry a failed Shizuku now."""
    with state_lock(args.state):
        state = load_state(args.state)
        reset_window(state)
        state["rish_retry_at"] = None
        save_state(args.state, state)
    print("cleared the screen-off drain window")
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
    """Return a finite, non-negative float for argparse."""
    number = finite_float(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return number


def positive_float(value: str) -> float:
    """Return a finite, positive float for argparse."""
    number = finite_float(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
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
        description="Stop apps that drain battery while the screen is off."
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
        default=None,
        help="JSONL check history (default: next to the state file)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    history = subparsers.add_parser("history", help="show recent drain checks")
    history.add_argument("count", nargs="?", type=nonnegative_int, default=20)
    history.set_defaults(func=cmd_history)

    poll = subparsers.add_parser("poll", help="check once and print events")
    poll.add_argument(
        "--min-idle",
        type=nonnegative_float,
        default=DEFAULT_MIN_IDLE_SECONDS,
        help="seconds the screen must have been off (default: %(default)s)",
    )
    poll.add_argument(
        "--min-window",
        type=nonnegative_float,
        default=DEFAULT_MIN_WINDOW_SECONDS,
        help="seconds between kill windows (default: %(default)s)",
    )
    poll.add_argument(
        "--min-mah",
        type=positive_float,
        default=DEFAULT_MIN_MAH,
        help="screen-off mAh needed before an app is stopped (default: %(default)s)",
    )
    poll.add_argument(
        "--max-kills",
        type=nonnegative_int,
        default=DEFAULT_MAX_KILLS,
        help="maximum apps stopped per window (default: %(default)s)",
    )
    poll.add_argument("--shell", help="shell prefix, e.g. 'rish -c'")
    poll.add_argument("--shell-timeout", type=nonnegative_float, default=20.0)
    poll.add_argument(
        "--force",
        action="store_true",
        help="report the cumulative estimate, ignoring timing guards (needs --dry-run)",
    )
    poll.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be stopped without stopping it",
    )
    poll.add_argument(
        "--input",
        type=Path,
        help=argparse.SUPPRESS,
    )
    poll.add_argument("--now", type=finite_float, help=argparse.SUPPRESS)
    poll.set_defaults(func=cmd_poll)

    ranking = subparsers.add_parser(
        "ranking", help="print current screen-off mAh per package"
    )
    ranking.add_argument("--shell", help="shell prefix, e.g. 'rish -c'")
    ranking.add_argument("--shell-timeout", type=nonnegative_float, default=20.0)
    ranking.add_argument("--min-mah", type=nonnegative_float, default=0.0)
    ranking.add_argument("--input", type=Path, help=argparse.SUPPRESS)
    ranking.set_defaults(func=cmd_ranking)

    allow = subparsers.add_parser("allow", help="never auto-stop a package")
    allow.add_argument("package")
    allow.set_defaults(func=cmd_allow)

    unallow = subparsers.add_parser("unallow", help="remove a package from the allowlist")
    unallow.add_argument("package")
    unallow.set_defaults(func=cmd_unallow)

    reset = subparsers.add_parser("reset", help="forget the current window")
    reset.set_defaults(func=cmd_reset)

    status = subparsers.add_parser("status", help="show saved state")
    status.set_defaults(func=cmd_status)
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
