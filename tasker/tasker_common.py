# SPDX-License-Identifier: WTFPL

"""Helpers shared by the Tasker command-line scripts."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path


def configure_logging(args: argparse.Namespace) -> None:
    """Configure logging from a ``-v`` count flag."""
    level = logging.WARNING
    if args.verbose == 1:
        level = logging.INFO
    elif args.verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")


def find_rish() -> str | None:
    """Return the rish executable, including Termux's ``$HOME/bin`` fallback."""
    found = shutil.which("rish")
    if found:
        return found
    candidate = Path.home() / "bin" / "rish"
    return str(candidate) if candidate.is_file() else None


def shell_prefixes(
    shell: str | None, *, rish_first: bool = False
) -> list[list[str]]:
    """Return shell prefixes to try, optionally preferring rish."""
    if shell:
        return [shlex.split(shell)]
    prefixes: list[list[str]] = []
    rish = find_rish()
    if rish_first and rish:
        prefixes.append([rish, "-c"])
    prefixes.append(["sh", "-c"])
    if rish and not rish_first:
        prefixes.append([rish, "-c"])
    return prefixes


def run_script(
    script: str, prefix: list[str], *, timeout: float = 20.0
) -> subprocess.CompletedProcess[str]:
    """Run *script* through a shell prefix, merging stdout and stderr.

    Shizuku's rish forwards remote output to either the local stdout or stderr
    depending on how the remote shell schedules each command. Both streams are
    part of the collector output here.
    """
    logging.getLogger(__name__).debug("running %s -c %s", " ".join(prefix), script)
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
    timeout: float = 20.0,
    marker: str = "",
    error_marker: str = "",
    missing_hint: str = "no Android shell data (is Shizuku running?)",
    no_output_hint: str = "no output from dumpsys",
    empty_success: bool = False,
    rish_first: bool = False,
) -> tuple[str, str]:
    """Run a collector script, returning its output and any diagnostic text.

    *marker* is the section header the script prints first. Output without it
    is a failed read (such as a missing Shizuku connection), not data.
    *error_marker* lets the script report a read failure even when it still
    printed the section header. *empty_success* treats a successful run with
    no output as a valid empty read.
    """
    diagnostics: list[str] = []
    for prefix in shell_prefixes(shell, rish_first=rish_first):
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
                f"exit code {result.returncode}; {missing_hint}"
            )
            diagnostics.append(f"{' '.join(prefix)}: {message}")
            continue
        if output.strip():
            return output, ""
        if empty_success and result.returncode == 0:
            return "", ""
        diagnostics.append(
            f"{' '.join(prefix)}: exit code {result.returncode}; {missing_hint}"
        )
    return "", "; ".join(diagnostics) or no_output_hint


def event_field(value: str) -> str:
    """Keep one event on one line with no field separator."""
    return " ".join(str(value).replace("|", "/").split())


def read_state(
    path: Path,
    defaults: dict[str, object],
    *,
    logger: logging.Logger | None = None,
) -> dict[str, object]:
    """Load a JSON state document over *defaults*.

    Missing, unreadable, and non-object files fall back to *defaults* so a
    damaged state file does not stop a scheduled helper.
    """
    if not path.exists():
        return dict(defaults)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        (logger or logging.getLogger(__name__)).warning(
            "ignoring unreadable state %s: %s", path, error
        )
        return dict(defaults)
    if not isinstance(data, dict):
        return dict(defaults)
    state = dict(defaults)
    state.update(data)
    return state


def save_state(path: Path, state: dict[str, object]) -> None:
    """Write state atomically with private permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        logging.getLogger(__name__).debug("could not restrict %s", path.parent)
    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        handle.write(payload)
        temporary = Path(handle.name)
    temporary.chmod(0o600)
    os.replace(temporary, path)
