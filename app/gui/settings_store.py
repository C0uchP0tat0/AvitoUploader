"""Persistent GUI settings state (not .env). No hardcoded field defaults."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.paths import ROOT

SETTINGS_PATH = ROOT / "data" / "avito_gui_settings.json"

SETTING_KEYS: tuple[str, ...] = (
    "AVITO_CLIENT_ID",
    "AVITO_CLIENT_SECRET",
    "AVITO_FEED_ADDRESS",
    "AVITO_FEED_PHONE",
    "AVITO_FEED_URL",
    "AVITO_FEED_NAME",
    "AVITO_REPORT_EMAIL",
)


def _read_dotenv_values(env_path: Path) -> dict[str, str]:
    """Read known keys from a .env file (one-time migrate only)."""
    out: dict[str, str] = {}
    if not env_path.exists():
        return out
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key not in SETTING_KEYS:
            continue
        value = value.strip().strip("'").strip('"')
        out[key] = value
    return out


def load_settings(path: Path | None = None) -> dict[str, str]:
    """Load settings from JSON state. Missing keys → empty string.

    If the state file does not exist yet, copy known keys from .env once
    into the state file (GUI then uses only the JSON state).
    """
    target = path or SETTINGS_PATH
    raw: dict[str, Any] = {}
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                values = data.get("values") if isinstance(data.get("values"), dict) else data
                if isinstance(values, dict):
                    raw = values
        except (OSError, json.JSONDecodeError):
            raw = {}
    elif path is None:
        migrated = _read_dotenv_values(ROOT / ".env")
        if any(migrated.values()):
            save_settings(migrated, target)
            raw = migrated
    return {key: str(raw.get(key) or "").strip() for key in SETTING_KEYS}


def save_settings(values: dict[str, str], path: Path | None = None) -> Path:
    """Save settings state to JSON (only known keys, no defaults filled in)."""
    target = path or SETTINGS_PATH
    payload = {
        "version": 1,
        "values": {key: str(values.get(key, "")).strip() for key in SETTING_KEYS},
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
