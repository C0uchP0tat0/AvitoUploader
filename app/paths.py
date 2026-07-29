"""Project root / resource paths (dev + frozen PyInstaller)."""
from __future__ import annotations

import sys
from pathlib import Path


def project_root() -> Path:
    """Writable app root: repo root in dev, folder with .exe when frozen."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def resource_root() -> Path:
    """Read-only bundled resources (data/*.json). Same as project_root in onedir."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass)
            if (bundled / "data").exists():
                return bundled
        return Path(sys.executable).resolve().parent
    return project_root()


def ensure_work_dirs() -> None:
    root = project_root()
    (root / "data").mkdir(parents=True, exist_ok=True)
    (root / "data" / "uploads").mkdir(parents=True, exist_ok=True)
    (root / "output").mkdir(parents=True, exist_ok=True)


ROOT = project_root()
RESOURCE_ROOT = resource_root()
