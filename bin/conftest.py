"""Shared pytest fixtures for the scripts in this directory."""

import importlib.machinery
import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent


def _safe_module_name(filename: str) -> str:
    """Return a valid module name derived from *filename*."""
    return re.sub(r"\W|^(?=\d)", "_", Path(filename).name)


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
