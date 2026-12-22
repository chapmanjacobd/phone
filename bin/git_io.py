"""Encoding-safe standard streams for git helper commands."""

from __future__ import annotations

import sys


def configure_stdio() -> None:
    """Allow decoded Git bytes to pass through the process's text streams."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="surrogateescape")
