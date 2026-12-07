"""Shared fixtures for the Android config snapshot tests."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ANDROID_DIR = Path(__file__).parents[1]
if str(ANDROID_DIR) not in sys.path:
    sys.path.insert(0, str(ANDROID_DIR))


def _load(name: str, filename: str) -> ModuleType:
    loader = importlib.machinery.SourceFileLoader(name, str(ANDROID_DIR / filename))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def snap() -> ModuleType:
    """Load android/snapshot.py as a module."""
    return _load("android_snapshot", "snapshot.py")


@pytest.fixture(scope="session")
def restore() -> ModuleType:
    """Load android/restore.py as a module."""
    return _load("android_restore", "restore.py")


@pytest.fixture
def tracked_dir(tmp_path: Path) -> Path:
    """Write a small tracked snapshot covering every restore category."""
    files = {
        "apps-system.txt": "com.google.android.ims\n",
        "apps-com.android.vending.txt": "com.whatsapp\n",
        "apps-disabled.txt": "com.google.android.ims\n",
        "apps-system-uninstalled.txt": "com.android.virtualization.terminal\n",
        "settings-system.tsv": "font_scale\t1.1\ntime_12_24\t24\n",
        "settings-secure.tsv": (
            "accessibility_enabled\t1\n"
            "adaptive_sleep\tnull\n"
            "enabled_accessibility_services\tcom.a/.Svc\n"
            "enabled_notification_listeners\tcom.c/.Nls\n"
            "default_input_method\tcom.google.android.inputmethod.latin/"
            "com.android.inputmethod.latin.LatinIME\n"
            "enabled_input_methods\tcom.google.android.inputmethod.latin/"
            "com.android.inputmethod.latin.LatinIME\n"
            "sysui_qs_tiles\twifi,cell,custom(com.foo/.Tile)\n"
        ),
        "settings-global.tsv": (
            "cached_apps_freezer\tdisabled\n"
            "private_dns_mode\topportunistic\n"
        ),
        "roles.tsv": (
            "0\tandroid.app.role.SMS\tcom.google.android.apps.messaging\n"
            "999\tandroid.app.role.BROWSER\tcom.android.chrome\n"
        ),
        "quick-settings-tiles.txt": "wifi\ncell\ncustom(com.foo/.Tile)\n",
    }
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    return tmp_path
