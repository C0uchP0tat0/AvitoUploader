"""Shared product loading from InSales CSV / XLSX."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from app.avito_feed_converter import CategoryProfile, iter_insales_table
from app.paths import RESOURCE_ROOT, ROOT

UPLOAD_DIR = ROOT / "data" / "uploads"
PRODUCTS_PATH = UPLOAD_DIR / "current_products.json"
CATEGORIES_FLAT_PATH = ROOT / "data" / "avito_categories_flat.json"
# Bundled catalog when frozen and work dir has no flat file yet.
_CATEGORIES_FLAT_FALLBACK = RESOURCE_ROOT / "data" / "avito_categories_flat.json"
FEED_OUTPUT_PATH = ROOT / "output" / "avito_feed.xml"


def avito_leaf_catalog() -> list[dict[str, str]]:
    """Official Avito leaf categories from downloaded user-docs tree."""
    path = CATEGORIES_FLAT_PATH
    if not path.exists() and _CATEGORIES_FLAT_FALLBACK.exists():
        path = _CATEGORIES_FLAT_FALLBACK
    if not path.exists():
        return profile_catalog()
    data = json.loads(path.read_text(encoding="utf-8"))
    items: list[dict[str, str]] = []
    for row in data:
        if not isinstance(row, dict) or not row.get("is_leaf"):
            continue
        slug = (row.get("slug") or "").strip()
        name = (row.get("name") or "").strip()
        path = (row.get("path") or "").strip()
        if not slug or not path:
            continue
        # Top-level Avito Category = first segment of path
        top = path.split(" / ", 1)[0] if " / " in path else path
        items.append(
            {
                "slug": slug,
                "name": name,
                "label": path,
                "category": top,
            }
        )
    items.sort(key=lambda x: x["label"].casefold())
    return items


def profile_catalog() -> list[dict[str, str]]:
    import app.avito_feed_converter as conv

    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for attr in dir(conv):
        if not attr.startswith("PROFILE_"):
            continue
        profile = getattr(conv, attr)
        if not isinstance(profile, CategoryProfile):
            continue
        category = profile.tags.get("Category") or ""
        leaf = (
            profile.tags.get("SparePartType")
            or profile.tags.get("GoodsSubType")
            or profile.tags.get("TourismType")
            or profile.tags.get("ProductType")
            or profile.tags.get("AccessoryType")
            or profile.tags.get("GoodsType")
            or profile.slug
        )
        label = f"{category} / {leaf}" if category else profile.slug
        if label in seen:
            continue
        seen.add(label)
        items.append(
            {
                "slug": profile.slug,
                "name": leaf,
                "label": label,
                "category": category,
            }
        )
    items.sort(key=lambda x: x["label"].casefold())
    return items


def row_to_product(row: dict[str, str], index: int) -> dict[str, Any]:
    name = (row.get("Название товара или услуги") or row.get("Тег title") or "").strip()
    article = (
        row.get("Артикул")
        or row.get("ID товара")
        or row.get("Внешний ID")
        or row.get("ID варианта")
        or ""
    ).strip()
    tip = html.unescape((row.get("Параметр: Тип") or "").strip())
    brand = (
        row.get("Параметр: Бренд") or row.get("Параметр: Производитель") or ""
    ).strip()
    price = (row.get("Цена продажи") or "").strip()
    stock = (row.get("Остаток") or "").strip()
    wb = (row.get("Параметр: Категория товара в Wildberries") or "").strip()
    ozon = (row.get("Параметр: Категория товара в OZON") or "").strip()
    oem = (
        row.get("Параметр: Артикул производителя")
        or row.get("Параметр: OEM")
        or ""
    ).strip()
    analogs = (row.get("Параметр: Аналоги") or "").strip()
    images_raw = row.get("Изображения") or row.get("Изображения варианта") or ""
    image = ""
    for part in str(images_raw).replace(";", " ").split():
        if part.startswith("http"):
            image = part
            break
    return {
        "id": article or f"row-{index}",
        "name": name,
        "article": article,
        "tip": tip,
        "brand": brand,
        "price": price,
        "stock": stock,
        "wb": wb,
        "ozon": ozon,
        "oem": oem,
        "analogs": analogs,
        "image": image,
    }


def load_products_meta() -> dict[str, Any]:
    if not PRODUCTS_PATH.exists():
        return {"source": "", "source_path": "", "count": 0, "products": []}
    data = json.loads(PRODUCTS_PATH.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"source": "", "source_path": "", "count": len(data), "products": list(data)}
    return {
        "source": str(data.get("source") or ""),
        "source_path": str(data.get("source_path") or ""),
        "count": int(data.get("count") or len(data.get("products") or [])),
        "products": list(data.get("products") or []),
    }


def load_products_cache() -> list[dict[str, Any]]:
    return list(load_products_meta().get("products") or [])


def save_products_cache(
    products: list[dict[str, Any]],
    source: str,
    *,
    source_path: str | Path | None = None,
) -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": source,
        "source_path": str(source_path) if source_path else "",
        "count": len(products),
        "products": products,
    }
    # Compact JSON: indent=2 on large catalogs freezes the UI for seconds.
    PRODUCTS_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def import_catalog(path: Path) -> list[dict[str, Any]]:
    """Import InSales CSV or XLSX into the products cache."""
    path = Path(path)
    products: list[dict[str, Any]] = []
    for index, row in enumerate(iter_insales_table(path), start=1):
        product = row_to_product(row, index)
        if product["name"]:
            products.append(product)
    save_products_cache(products, path.name, source_path=path.resolve())
    return products


def import_csv(csv_path: Path) -> list[dict[str, Any]]:
    """Backward-compatible alias."""
    return import_catalog(csv_path)
