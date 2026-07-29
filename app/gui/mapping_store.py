"""Category mapping store: name → category path (+ optional slug/fields)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.paths import ROOT

MAPPING_PATH = ROOT / "data" / "category_mapping.json"


def default_mapping() -> dict[str, Any]:
    return {"version": 2, "mappings": {}}


def _normalize_entry(value: Any) -> dict[str, Any] | None:
    if isinstance(value, str):
        path = value.strip()
        return {"path": path, "slug": "", "fields": {}} if path else None
    if isinstance(value, dict):
        path = str(value.get("path") or value.get("category") or "").strip()
        if not path:
            return None
        fields = value.get("fields") or {}
        if not isinstance(fields, dict):
            fields = {}
        return {
            "path": path,
            "slug": str(value.get("slug") or "").strip(),
            "fields": {
                str(k).strip(): str(v).strip()
                for k, v in fields.items()
                if str(k).strip() and str(v).strip()
            },
        }
    return None


def load_mapping(path: Path | None = None) -> dict[str, Any]:
    target = path or MAPPING_PATH
    if not target.exists():
        data = default_mapping()
        save_mapping(data, target)
        return data
    data = json.loads(target.read_text(encoding="utf-8"))
    raw_mappings = data.get("mappings")
    if not isinstance(raw_mappings, dict):
        return default_mapping()
    mappings: dict[str, Any] = {}
    for key, value in raw_mappings.items():
        name = str(key).strip()
        entry = _normalize_entry(value)
        if name and entry:
            mappings[name] = entry
    return {"version": 2, "mappings": mappings}


def save_mapping(data: dict[str, Any], path: Path | None = None) -> Path:
    target = path or MAPPING_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    mappings: dict[str, Any] = {}
    for key, value in (data.get("mappings") or {}).items():
        name = str(key).strip()
        entry = _normalize_entry(value)
        if name and entry:
            mappings[name] = entry
    payload = {"version": 2, "mappings": mappings}
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def get_entry(name: str, mapping: dict[str, Any] | None = None) -> dict[str, Any] | None:
    data = mapping if mapping is not None else load_mapping()
    value = (data.get("mappings") or {}).get(name.strip())
    return _normalize_entry(value)


def get_category(name: str, mapping: dict[str, Any] | None = None) -> str | None:
    entry = get_entry(name, mapping)
    return entry["path"] if entry else None


def set_category(
    name: str,
    category: str,
    path: Path | None = None,
    *,
    slug: str = "",
    fields: dict[str, str] | None = None,
) -> dict[str, Any]:
    data = load_mapping(path)
    name = name.strip()
    category = category.strip()
    if not name:
        raise ValueError("empty product name")
    if category:
        data.setdefault("mappings", {})[name] = {
            "path": category,
            "slug": (slug or "").strip(),
            "fields": {
                str(k).strip(): str(v).strip()
                for k, v in (fields or {}).items()
                if str(k).strip() and str(v).strip()
            },
        }
    else:
        data.get("mappings", {}).pop(name, None)
    save_mapping(data, path)
    return data
