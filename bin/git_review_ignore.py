"""Shared ignore patterns for git sample-files and git audit.

Patterns are shell-style globs matched case-insensitively against both the
repository-relative path and the basename. The default config file is
``$XDG_CONFIG_HOME/git/review-ignore`` (``~/.config/git/review-ignore`` when
XDG_CONFIG_HOME is unset). Set ``GIT_REVIEW_IGNORE`` to use another file.
Blank lines and lines starting with ``#`` are ignored.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Sequence
from pathlib import Path

CONFIG_ENV = "GIT_REVIEW_IGNORE"
CONFIG_NAME = "review-ignore"

DEFAULT_PATTERNS = (
    # Graphics and media
    "*.svg",
    "*.svgz",
    "*.png",
    "*.apng",
    "*.jpg",
    "*.jpeg",
    "*.jfif",
    "*.gif",
    "*.webp",
    "*.avif",
    "*.ico",
    "*.cur",
    "*.bmp",
    "*.tif",
    "*.tiff",
    "*.psd",
    "*.xcf",
    "*.ai",
    "*.eps",
    "*.pdf",
    "*.ps",
    "*.heic",
    "*.heif",
    "*.mp3",
    "*.wav",
    "*.flac",
    "*.ogg",
    "*.opus",
    "*.m4a",
    "*.aac",
    "*.mp4",
    "*.m4v",
    "*.mov",
    "*.mkv",
    "*.webm",
    "*.avi",
    "*.wmv",
    # Fonts
    "*.woff",
    "*.woff2",
    "*.ttf",
    "*.otf",
    "*.eot",
    # Archives, binaries, and generated files
    "*.bin",
    "*.exe",
    "*.so",
    "*.dylib",
    "*.dll",
    "*.o",
    "*.a",
    "*.class",
    "*.jar",
    "*.zip",
    "*.tar",
    "*.gz",
    "*.bz2",
    "*.xz",
    "*.7z",
    "*.rar",
    "*.wasm",
    "*.lock",
    "*.map",
    "*.snap",
    "bun.lockb",
    "cargo.lock",
    "composer.lock",
    "deno.lock",
    "flake.lock",
    "gemfile.lock",
    "go.sum",
    "npm-shrinkwrap.json",
    "package-lock.json",
    "pipfile.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "yarn.lock",
    # Minified assets
    "*.min.js",
    "*.min.css",
)


def config_path() -> Path:
    """Return the active review-ignore pattern file."""
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home else Path.home() / ".config"
    return base / "git" / CONFIG_NAME


def load_patterns() -> tuple[str, ...]:
    """Return patterns from the config file, or the built-in defaults."""
    path = config_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return DEFAULT_PATTERNS
    patterns = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        patterns.append(stripped)
    return tuple(patterns)


def is_ignored(path: str, patterns: Sequence[str]) -> bool:
    """Return whether *path* matches any ignore pattern."""
    lowered = path.lower()
    basename = lowered.rsplit("/", 1)[-1]
    for raw_pattern in patterns:
        pattern = raw_pattern.lower()
        if fnmatch.fnmatchcase(lowered, pattern) or fnmatch.fnmatchcase(
            basename, pattern
        ):
            return True
    return False
