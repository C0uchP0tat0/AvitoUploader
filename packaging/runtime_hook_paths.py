"""Ensure work directories exist next to the frozen executable."""
from __future__ import annotations

import sys
from pathlib import Path


def _ensure() -> None:
    if not getattr(sys, "frozen", False):
        return
    root = Path(sys.executable).resolve().parent
    for rel in ("data", "data/uploads", "output", "assets"):
        (root / rel).mkdir(parents=True, exist_ok=True)


_ensure()
