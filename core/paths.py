"""PyInstaller-safe path helpers for script and frozen EXE execution."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """Return the writable application root directory (EXE folder when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resolve_path(path_value: str | Path, base_dir: Path | None = None) -> Path:
    """Resolve relative paths against base_dir (defaults to get_app_dir())."""
    target = Path(path_value)
    if target.is_absolute():
        return target
    root = base_dir if base_dir is not None else get_app_dir()
    return (root / target).resolve()
