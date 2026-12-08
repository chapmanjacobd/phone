#!/usr/bin/env pytest
"""Tests for syncthing.status.py using a fake Syncthing REST API."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("syncthing.status.py")
API_KEY = "test-key"

RECENT = datetime.now(UTC).isoformat()
OLD = (datetime.now(UTC) - timedelta(hours=2)).isoformat()

CONFIG = {
    "devices": [
        {"deviceID": "LOCAL-ID", "name": "laptop"},
        {"deviceID": "REMOTE-ID-123", "name": "phone"},
        {"deviceID": "OTHER-ID", "name": "nas"},
    ],
    "folders": [
        {"id": "docs", "label": "Documents", "paused": False},
        {"id": "media", "label": "", "paused": True},
    ],
}

RESPONSES = {
    "system/status": {"myID": "LOCAL-ID"},
    "system/config": CONFIG,
    "system/connections": {
        "connections": {
            "REMOTE-ID-123": {"connected": True, "paused": False, "type": "tcp-client"},
            "OTHER-ID": {"connected": False, "paused": True},
        }
    },
    "db/status?folder=docs": {"state": "idle", "errors": 0, "needBytes": 2097152},
    "events/disk?limit=5&timeout=1": [
        {
            "time": "2024-01-02T03:04:05.123456789Z",
            "data": {
                "path": "a.txt",
                "folderID": "docs",
                "action": "added",
                "modifiedBy": "REMOTE-ID-123",
            },
        },
        {
            "time": "2024-01-02T03:04:05.123456789Z",
            "data": {
                "path": "b.txt",
                "folderID": "media",
                "action": "deleted",
                "modifiedBy": "OTHER",
            },
        },
    ],
    "system/log": {
        "messages": [
            {"when": OLD, "message": "old message"},
            {"when": RECENT, "message": "started"},
        ]
    },
    "system/error": {"errors": [{"when": RECENT, "message": "disk full"}]},
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.headers.get("X-API-Key") != API_KEY:
            self.send_error(403)
            return
        path = self.path.removeprefix("/rest/")
        if path not in RESPONSES:
            self.send_error(404)
            return
        body = json.dumps(RESPONSES[path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def api_address() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_status(address: str, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("SYNCTHING_CONFIG_FILE", None)
    env.update(
        {
            "SYNCTHING_ADDRESS": address,
            "SYNCTHING_API_KEY": API_KEY,
            "NO_COLOR": "1",
            **env_extra,
        }
    )
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_summary_shows_devices_folders_and_changes(api_address: str) -> None:
    result = run_status(api_address)

    assert result.returncode == 0, result.stderr
    assert "Local device: laptop" in result.stdout
    assert "phone: tcp-client" in result.stdout
    assert "nas: paused" in result.stdout
    assert "Documents: out of sync (2.0MiB)" in result.stdout
    assert "media: paused" in result.stdout
    assert "2024-01-02T03:04:05 phone Documents +a.txt" in result.stdout
    assert "2024-01-02T03:04:05 nas media -b.txt" in result.stdout
    assert "ERRORS:" in result.stdout
    assert "disk full" in result.stdout


def test_verbose_adds_ids_and_recent_log(api_address: str) -> None:
    result = run_status(api_address, "-v")

    assert result.returncode == 0, result.stderr
    assert "Local device: laptop (LOCAL-ID)" in result.stdout
    assert "phone: tcp-client (REMOTE-ID-123)" in result.stdout
    assert "Documents (docs): out of sync (2.0MiB)" in result.stdout
    assert "Last log entries:" in result.stdout
    assert "started" in result.stdout
    assert "old message" not in result.stdout


def test_api_key_is_read_from_config_file(api_address: str, tmp_path: Path) -> None:
    config = tmp_path / "config.xml"
    config.write_text(f"<configuration><apikey>{API_KEY}</apikey></configuration>")
    env = {
        "SYNCTHING_API_KEY": "",
        "SYNCTHING_CONFIG_FILE": str(config),
    }

    result = run_status(api_address, **env)

    assert result.returncode == 0, result.stderr
    assert "Local device: laptop" in result.stdout


def test_missing_api_key_fails() -> None:
    env = os.environ.copy()
    env.pop("SYNCTHING_API_KEY", None)
    env["SYNCTHING_CONFIG_FILE"] = "/nonexistent/config.xml"

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "No API key in env" in result.stderr


def test_wrong_api_key_reports_the_api_error(api_address: str) -> None:
    result = run_status(api_address, SYNCTHING_API_KEY="wrong")

    assert result.returncode == 1
    assert "Error from Syncthing API" in result.stderr
