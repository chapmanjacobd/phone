#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for pkill.py."""

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

import pkill

os.chdir(Path(__file__).parent)

SCRIPT = Path(__file__).with_name("pkill.py")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def start_sleep(seconds: int = 60) -> subprocess.Popen[bytes]:
    proc = subprocess.Popen(["sleep", str(seconds)])
    time.sleep(0.1)
    return proc


def stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.kill()
    proc.wait()


@pytest.mark.parametrize(
    ("human", "seconds"),
    [
        ("30", 1800),  # lb's duration parser defaults to minutes
        ("30s", 30),
        ("30m", 1800),
        ("30mins", 1800),
        ("30h", 108000),
        ("30 hour", 108000),
        ("1 week", 604800),
        ("30d", 2592000),
        ("3.5mo", 9072000),
        ("3.5 years", 110376000),
        ("800ms", 0.8),
        ("0.8s", 0.8),
    ],
)
def test_human_to_seconds(human: str, seconds: float) -> None:
    assert pkill.human_to_seconds(human) == pytest.approx(seconds)


@pytest.mark.parametrize("bad", ["", "forever", "h", "5 fortnights", "5x"])
def test_human_to_seconds_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        pkill.human_to_seconds(bad)


@pytest.mark.parametrize(
    ("age", "durations", "minimums", "maximums", "expected"),
    [
        # -d 5 means exactly 5 minutes, like `lb -d 5`
        (300, ["5"], [], [], True),
        (299, ["5"], [], [], False),
        # -d-5 means at most 5 minutes
        (299, ["-5"], [], [], True),
        (301, ["-5"], [], [], False),
        # -d+5 means at least 5 minutes
        (301, ["+5"], [], [], True),
        (299, ["+5"], [], [], False),
        # > and < are strict bounds
        (301, [">5"], [], [], True),
        (300, [">5"], [], [], False),
        (299, ["<5"], [], [], True),
        (300, ["<5"], [], [], False),
        # 5%10 means 5 minutes plus or minus 10 percent: 270..330 seconds
        (270, ["5%10"], [], [], True),
        (330, ["5%10"], [], [], True),
        (269, ["5%10"], [], [], False),
        (331, ["5%10"], [], [], False),
        # --min-age and --max-age are inclusive
        (300, [], ["5"], [], True),
        (299.9, [], ["5"], [], False),
        (300, [], [], ["5"], True),
        (300.1, [], [], ["5"], False),
        # every constraint must match
        (360, ["+5"], ["1"], ["7"], True),
        (421, ["+5"], ["1"], ["7"], False),
    ],
)
def test_age_matches(
    age: float,
    durations: list[str],
    minimums: list[str],
    maximums: list[str],
    expected: bool,
) -> None:
    assert pkill.age_matches(age, durations, minimums, maximums) is expected


def test_process_age_of_fresh_process() -> None:
    proc = start_sleep()
    try:
        age = pkill.process_age(proc.pid)
        assert age is not None
        assert 0 <= age < 5
    finally:
        stop(proc)


def test_count_respects_age_filters() -> None:
    proc = start_sleep()
    try:
        young = run("--count", "--pid", str(proc.pid), "--max-age", "1h")
        assert young.returncode == 0
        assert young.stdout.strip() == "1"

        old = run("--count", "--pid", str(proc.pid), "--min-age", "1h")
        assert old.returncode == 1
        assert old.stdout.strip() == "0"
    finally:
        stop(proc)


def test_duration_flag_matches_lb_interface() -> None:
    proc = start_sleep()
    try:
        young = run("--dry-run", "--pid", str(proc.pid), "-d-5")
        assert young.returncode == 0
        assert str(proc.pid) in young.stdout

        old = run("--dry-run", "--pid", str(proc.pid), "-d+1h")
        assert old.returncode == 1
        assert str(proc.pid) not in old.stdout
    finally:
        stop(proc)


def test_started_within_and_before_aliases() -> None:
    proc = start_sleep()
    try:
        within = run("--dry-run", "--pid", str(proc.pid), "--started-within", "1h")
        assert within.returncode == 0
        assert str(proc.pid) in within.stdout

        before = run("--dry-run", "--pid", str(proc.pid), "--started-before", "1h")
        assert before.returncode == 1
        assert str(proc.pid) not in before.stdout
    finally:
        stop(proc)


def test_signal_short_option_is_accepted() -> None:
    proc = start_sleep()
    try:
        result = run("--dry-run", "--pid", str(proc.pid), "-9")
        assert result.returncode == 0
        assert str(proc.pid) in result.stdout
    finally:
        stop(proc)


def test_kills_only_the_selected_process() -> None:
    proc = start_sleep()
    try:
        result = run("--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert proc.wait(timeout=5) == -15  # SIGTERM
    finally:
        stop(proc)


def test_never_matches_its_own_process() -> None:
    token = f"pkill-self-{uuid.uuid4().hex}"
    # --allow-ancestors lets pgrep see this script's own parent process. The
    # script's command line contains the token, so only the explicit self
    # exclusion keeps it out of the result.
    result = run("--dry-run", "--allow-ancestors", "-f", token)
    assert result.returncode == 1
    assert result.stdout == ""


def test_ignores_ancestor_processes_by_default() -> None:
    token = f"pkill-ancestor-{uuid.uuid4().hex}"
    inner = f"{sys.executable} {SCRIPT} --dry-run -f {token}"
    result = subprocess.run(
        ["sh", "-c", f"{inner}; true"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == ""

    inner = f"{sys.executable} {SCRIPT} --dry-run --allow-ancestors -f {token}"
    result = subprocess.run(
        ["sh", "-c", f"{inner}; true"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout != ""
