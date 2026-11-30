# SPDX-License-Identifier: WTFPL

"""Shared loading helpers for the Tasker script tests."""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

TASKER_DIR = Path(__file__).parents[1]
if str(TASKER_DIR) not in sys.path:
    sys.path.insert(0, str(TASKER_DIR))

tasker_common = importlib.import_module("tasker_common")


def load_script(name: str, filename: str) -> ModuleType:
    """Load one of the Tasker scripts as an importable module."""
    loader = importlib.machinery.SourceFileLoader(name, str(TASKER_DIR / filename))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module
