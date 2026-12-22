#!/usr/bin/env pytest
"""Tests for encoding-safe standard streams."""

from __future__ import annotations

import io
import sys

from git_io import configure_stdio


def test_configure_stdio_round_trips_surrogateescaped_bytes(monkeypatch) -> None:
    """Decoded invalid Git bytes can be written back without an encoding error."""
    stdout_bytes = io.BytesIO()
    stderr_bytes = io.BytesIO()
    stdout = io.TextIOWrapper(stdout_bytes, encoding="utf-8")
    stderr = io.TextIOWrapper(stderr_bytes, encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    configure_stdio()
    stdout.write("\udcff")
    stderr.write("\udcfe")
    stdout.flush()
    stderr.flush()

    assert stdout_bytes.getvalue() == b"\xff"
    assert stderr_bytes.getvalue() == b"\xfe"
