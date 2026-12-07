#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for pkill.py."""

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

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


def test_kills_only_the_selected_process() -> None:
    proc = start_sleep()
    try:
        result = run("--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert proc.wait(timeout=5) == -15  # SIGTERM
    finally:
        stop(proc)


def test_signal_short_option_is_accepted() -> None:
    proc = start_sleep()
    try:
        result = run("-9", "--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert proc.wait(timeout=5) == -9
    finally:
        stop(proc)


def test_dry_run_does_not_kill() -> None:
    proc = start_sleep()
    try:
        result = run("--dry-run", "--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert result.stdout.startswith(f"{proc.pid} ")
        assert "sleep 60" in result.stdout
        assert proc.poll() is None
    finally:
        stop(proc)


def test_count_does_not_kill() -> None:
    proc = start_sleep()
    try:
        result = run("-c", "--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert result.stdout.strip() == "1"
        assert proc.poll() is None
    finally:
        stop(proc)


def test_echo_reports_the_killed_process() -> None:
    proc = start_sleep()
    try:
        result = run("-e", "--pid", str(proc.pid), "--max-age", "1h")
        assert result.returncode == 0
        assert "killed" in result.stdout
        assert str(proc.pid) in result.stdout
        assert proc.wait(timeout=5) == -15
    finally:
        stop(proc)


def test_never_kills_its_own_process() -> None:
    token = f"pkill-self-{uuid.uuid4().hex}"
    # The wrapper lets pgrep see pkill.py itself, but pkill.py must still
    # exclude its own PID before signaling.
    result = run("--dry-run", "--allow-ancestors", "-f", token)
    assert result.returncode == 1
    assert result.stdout == ""
