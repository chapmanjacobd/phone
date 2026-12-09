"""Shared pytest fixtures for the scripts in this directory."""

import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent

# A fixed commit date keeps rewritten commits and their SHAs stable.
GIT_DATE = "1700000000 +0000"
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Test User",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test User",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_AUTHOR_DATE": GIT_DATE,
    "GIT_COMMITTER_DATE": GIT_DATE,
}


def _safe_module_name(filename: str) -> str:
    """Return a valid module name derived from *filename*."""
    return re.sub(r"\W|^(?=\d)", "_", Path(filename).name)


class GitRepo:
    """A disposable repository with a deterministic environment."""

    def __init__(self, path: Path):
        self.path = path

    @property
    def env(self) -> dict[str, str]:
        """Return the current environment used for git and scripts."""
        return os.environ.copy()

    def run_git(
        self,
        *args: str,
        check: bool = True,
        input: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run git in the repository and return the completed process."""
        result = subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=self.env,
            text=True,
            input=input,
            capture_output=True,
            check=False,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"git {' '.join(args)} failed with {result.returncode}:\n"
                f"{result.stdout}{result.stderr}"
            )
        return result

    def output(self, *args: str) -> str:
        """Return stripped stdout from a successful git command."""
        return self.run_git(*args).stdout.strip()

    def rev_parse(self, revision: str = "HEAD") -> str:
        """Resolve *revision* to an object ID."""
        return self.output("rev-parse", revision)

    def file(self, path: str | Path) -> Path:
        """Return an absolute path inside the repository."""
        return self.path / path

    def commit_file(self, path: str, content: str | bytes, message: str) -> str:
        """Write *path*, commit it, and return the new commit SHA."""
        target = self.file(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content)
        self.run_git("add", "--", path)
        self.run_git("commit", "-m", message)
        return self.rev_parse()

    def git_dir(self) -> Path:
        """Return the absolute path of the repository's git directory."""
        return Path(self.output("rev-parse", "--absolute-git-dir"))

    def git_path(self, marker: str) -> Path:
        """Return the path git uses for *marker* (for example rebase-merge)."""
        return Path(self.output("rev-parse", "--git-path", marker))

    def has_rebase_state(self) -> bool:
        """Return whether a rebase is in progress."""
        return any(
            self.git_path(marker).exists()
            for marker in ("rebase-merge", "rebase-apply")
        )

    def stash_entries(self) -> list[str]:
        """Return the current stash list."""
        return self.output("stash", "list").splitlines()

    def assert_no_transient_state(self) -> None:
        """Assert no rebase, stash, pending edit, or temporary index was left."""
        assert not self.has_rebase_state()
        assert self.stash_entries() == []
        assert (
            self.output("for-each-ref", "--format=%(refname)", "refs/git-review/") == ""
        )
        assert not (self.git_dir() / "index.lock").exists()


@pytest.fixture
def load_script():
    """Load a script by filename and return the executed module."""

    def load(filename: str, module_name: str | None = None):
        name = module_name or _safe_module_name(filename)
        loader = importlib.machinery.SourceFileLoader(name, str(ROOT / filename))
        spec = importlib.util.spec_from_loader(name, loader)
        assert spec is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        loader.exec_module(module)
        return module

    return load


@pytest.fixture
def run_fish():
    """Run a fish script by filename, skipping when fish is unavailable."""

    def run(
        script: str,
        *args: str,
        cwd: Path,
        env: dict[str, str] | None = None,
        input: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        fish = shutil.which("fish")
        if fish is None:
            pytest.skip("fish is not available")
        return subprocess.run(
            [fish, str(ROOT / script), *args],
            cwd=cwd,
            env=env if env is not None else os.environ.copy(),
            text=True,
            input=input,
            capture_output=True,
            check=False,
        )

    return run


@pytest.fixture
def git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitRepo:
    """Create a repository with a deterministic identity and isolated config."""
    home = tmp_path / "home"
    home.mkdir()

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    monkeypatch.setenv("TZ", "UTC")
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)

    repo = GitRepo(tmp_path)
    repo.run_git("init", "-q", "-b", "main")
    repo.run_git("config", "user.name", GIT_IDENTITY["GIT_AUTHOR_NAME"])
    repo.run_git("config", "user.email", GIT_IDENTITY["GIT_AUTHOR_EMAIL"])
    repo.run_git("config", "commit.gpgsign", "false")
    repo.run_git("config", "tag.gpgsign", "false")
    repo.run_git("config", "core.autocrlf", "false")
    monkeypatch.chdir(tmp_path)
    return repo
