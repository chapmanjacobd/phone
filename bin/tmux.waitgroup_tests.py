import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("tmux.waitgroup")


@pytest.mark.skipif(
    shutil.which("tmux") is None,
    reason="tmux is required",
)
def test_waitgroup_creates_and_reuses_work_session(tmp_path: Path) -> None:
    tmux_tmpdir = tmp_path / "tmux"
    tmux_tmpdir.mkdir()
    env = os.environ.copy()
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    env["TMUX_TMPDIR"] = str(tmux_tmpdir)
    socket = tmux_tmpdir / f"tmux-{os.getuid()}" / "default"

    try:
        for command in ("printf first", "printf second"):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), command],
                cwd=SCRIPT.parent.parent,
                env=env,
                capture_output=True,
                check=False,
                text=True,
            )
            assert result.returncode == 0, result.stderr

        sessions = subprocess.run(
            ["tmux", "-S", str(socket), "list-sessions", "-F", "#{session_name}"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert sessions.stdout.splitlines() == ["work"]
    finally:
        subprocess.run(
            ["tmux", "-S", str(socket), "kill-server"],
            env=env,
            capture_output=True,
            check=False,
        )
