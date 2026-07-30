"""Category suggestions + required Avito fields autofill for GUI."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.paths import RESOURCE_ROOT, ROOT

# Writable first (GUI download); bundled read-only as fallback when frozen.
FIELDS_DIR = ROOT / "data"
_FIELDS_DIRS = (ROOT / "data", RESOURCE_ROOT / "data")


# Always filled by feed converter / profile defaults — show but de-emphasize.
UNIVERSAL_TAGS = frozenset(
    {
        "Id",
        "Title",
        "Description",
        "Price",
        "Address",
        "Images",
        "ImageUrls",
        "ImageNames",
        "ContactPhone",
        "ManagerName",
        "DateBegin",
        "DateEnd",
        "ListingFee",
        "AdStatus",
        "AvitoId",
        "Latitude",
        "Longitude",
        "VideoURL",
        "VideoFileURL",
        "InternetCalls",
        "CallsDevices",
        "SellerAddressID",
    }
)

_STOPWORDS = frozenset(
    {
        "и",
        "для",
        "на",
        "из",
        "с",
        "в",
        "по",
        "к",
        "от",
        "до",
        "или",
        "the",
        "a",
        "of",
        "товар",
        "товары",
        "новый",
        "новая",
        "новое",
    }
)


def _norm(text: str) -> str:
    text = (text or "").casefold().replace("\xa0", " ")
    text = re.sub(r"[^\w\s/+-]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> set[str]:
    return {t for t in _norm(text).split() if len(t) >= 3 and t not in _STOPWORDS}


@lru_cache(maxsize=512)
def _fields_path_for(slug: str) -> Path:
    name = f"avito_fields_{slug}.json"
    for directory in _FIELDS_DIRS:
        path = directory / name
        if path.exists():
            return path
    return FIELDS_DIR / name


def clear_fields_caches() -> None:
    """Call after downloading new avito_fields_*.json files."""
    _fields_path_for.cache_clear()
    load_node_fields.cache_clear()
    iter_field_defs.cache_clear()


@lru_cache(maxsize=512)
def load_node_fields(slug: str) -> dict[str, Any] | None:
    path = _fields_path_for(slug)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


@lru_cache(maxsize=512)
def iter_field_defs(slug: str) -> tuple[dict[str, Any], ...]:
    data = load_node_fields(slug)
    if not data:
        return ()
    out: list[dict[str, Any]] = []
    for field in data.get("fields") or []:
        if not isinstance(field, dict):
            continue
        content = (field.get("content") or [{}])[0]
        if not isinstance(content, dict):
            content = {}
        values_raw = content.get("values") or []
        values: list[str] = []
        for item in values_raw:
            if isinstance(item, dict) and item.get("value") is not None:
                values.append(str(item["value"]))
            elif item is not None:
                values.append(str(item))
        default = None
        default_obj = content.get("default")
        if isinstance(default_obj, dict):
            default = default_obj.get("value")
        deps = [
            dep
            for dep in (content.get("dependencies") or [])
            if isinstance(dep, dict)
        ]
        out.append(
            {
                "tag": field.get("tag") or "",
                "label": field.get("label") or field.get("tag") or "",
                "required": bool(content.get("required")),
                "required_by_dependency": bool(content.get("required_by_dependency")),
                "dependencies": deps,
                "dependencies_text": list(content.get("dependencies_text") or []),
                "field_type": content.get("field_type") or "input",
                "is_catalog": bool(content.get("is_catalog")),
                "values": values,
                "default": str(default) if default is not None else None,
            }
        )
    return tuple(out)


def _dependency_is_active(
    dependency: dict[str, Any],
    context: dict[str, str],
) -> bool:
    """True when a schema dependency (e.g. Brand required if Condition=Новое) matches context."""
    if (dependency.get("action") or "").strip().casefold() != "required":
        return False
    pairs = dependency.get("pairs") or []
    if not pairs:
        return False
    clause = (dependency.get("clause") or "and").strip().casefold()
    hits: list[bool] = []
    for pair in pairs:
        if not isinstance(pair, dict):
            hits.append(False)
            continue
        source = str(pair.get("source_field_tag") or "").strip()
        allowed = {str(v) for v in (pair.get("values") or [])}
        current = (context.get(source) or "").strip()
        pair_clause = (pair.get("clause") or "value").strip().casefold()
        if pair_clause == "value":
            hits.append(bool(current) and (not allowed or current in allowed))
        elif pair_clause == "filled":
            hits.append(bool(current))
        else:
            hits.append(bool(current) and (not allowed or current in allowed))
    if not hits:
        return False
    if clause == "or":
        return any(hits)
    return all(hits)


def field_required_now(
    field: dict[str, Any],
    *,
    context: dict[str, str] | None = None,
) -> bool:
    """Absolute required OR dependency-required under current filled context."""
    if field.get("required"):
        return True
    ctx = context or {}
    for dep in field.get("dependencies") or []:
        if isinstance(dep, dict) and _dependency_is_active(dep, ctx):
            return True
    return False


def required_fields(
    slug: str,
    *,
    include_universal: bool = False,
    context: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    # Default assume Condition=Новое (autofill default). Pass Condition=Б/у to skip Brand/OEM deps.
    ctx = {"Condition": "Новое", **(context or {})}
    fields = [
        f
        for f in iter_field_defs(slug)
        if f.get("tag") and field_required_now(f, context=ctx)
    ]
    if not include_universal:
        fields = [f for f in fields if f["tag"] not in UNIVERSAL_TAGS]
    return fields


def suggest_categories(
    catalog: list[dict[str, str]],
    product: dict[str, Any],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Rank leaf categories by closeness to product name / tip / WB / OZON."""
    primary = " ".join(
        p
        for p in (
            product.get("name") or "",
            product.get("tip") or "",
            product.get("brand") or "",
        )
        if p
    )
    market = " ".join(p for p in (product.get("wb") or "", product.get("ozon") or "") if p)
    primary_n = _norm(primary)
    q_tokens = _tokens(primary)
    market_tokens = _tokens(market)
    if not primary_n and not market_tokens:
        return []

    boost_slugs: set[str] = set()
    try:
        from app.avito_feed_converter import FeedConfig, resolve_profile

        profile = resolve_profile(
            title=product.get("name") or "",
            tip=product.get("tip") or "",
            tip_tovar="",
            config=FeedConfig(),
            wb=product.get("wb") or "",
            ozon=product.get("ozon") or "",
        )
        if profile and profile.slug:
            boost_slugs.add(profile.slug)
    except Exception:  # noqa: BLE001
        pass

    def _soft_hits(a: set[str], b: set[str]) -> float:
        score = 0.0
        for qa in a:
            for qb in b:
                if qa == qb:
                    score += 2.0
                elif len(qa) >= 5 and len(qb) >= 5 and (
                    qa[:5] == qb[:5] or qa in qb or qb in qa
                ):
                    score += 1.0
        return score

    scored: list[tuple[float, dict[str, str]]] = []
    for item in catalog:
        name = item.get("name") or ""
        label = item.get("label") or ""
        slug = item.get("slug") or ""
        name_n = _norm(name)
        score = 0.0
        name_tokens = _tokens(name)
        path_tokens = _tokens(label)

        if slug in boost_slugs:
            overlap = _soft_hits(q_tokens, name_tokens) if q_tokens else 0.0
            score += 12.0 + (28.0 if overlap > 0 else 0.0)

        if name_n and primary_n and name_n in primary_n:
            score += 24.0 + min(len(name_n), 48) * 0.4
        if q_tokens and name_tokens:
            soft = _soft_hits(q_tokens, name_tokens)
            score += 12.0 * soft
            covered = 0
            for nt in name_tokens:
                if any(
                    nt == qt
                    or (
                        len(nt) >= 5
                        and len(qt) >= 5
                        and (nt[:5] == qt[:5] or nt in qt or qt in nt)
                    )
                    for qt in q_tokens
                ):
                    covered += 1
            if name_tokens:
                score += 20.0 * (covered / len(name_tokens))
        if q_tokens and path_tokens:
            score += 3.0 * _soft_hits(q_tokens, path_tokens)

        if market_tokens and name_tokens:
            score += 4.0 * _soft_hits(market_tokens, name_tokens)
        for marketplace in (product.get("wb") or "", product.get("ozon") or ""):
            m = _norm(marketplace)
            if not m:
                continue
            if name_n and name_n in m:
                score += 10.0 + min(len(name_n), 40) * 0.1
            for part in re.split(r"[/>]+", marketplace):
                pn = _norm(part)
                if not pn or len(pn) < 4:
                    continue
                if pn == name_n or pn in name_n or name_n in pn:
                    score += 6.0

        if len(name_n) <= 6:
            score *= 0.4
        elif len(name_n) <= 10:
            score *= 0.7

        if score <= 0:
            continue
        scored.append((score, item))

    scored.sort(
        key=lambda x: (-x[0], -len(x[1].get("name") or ""), x[1].get("label", ""))
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for score, item in scored:
        label = item.get("label") or ""
        if not label or label in seen:
            continue
        seen.add(label)
        out.append({**item, "score": round(score, 2)})
        if len(out) >= limit:
            break
    return out


def _match_select_value(raw: str, values: list[str]) -> str | None:
    if not raw or not values:
        return None
    raw_n = _norm(raw)
    for value in values:
        if _norm(value) == raw_n:
            return value
    for value in values:
        vn = _norm(value)
        if raw_n in vn or vn in raw_n:
            return value
    return None


def autofill_fields(
    slug: str,
    product: dict[str, Any],
    *,
    path: str = "",
    include_universal: bool = False,
    include_important_optional: bool = False,
) -> list[dict[str, Any]]:
    """Return schema fields with suggested values from schema + product."""
    # Usually we show only required fields in GUI.
    # When include_important_optional=True we also include optional taxonomy fields
    # so the user can fill them manually in the right pane.
    ctx = {"Condition": "Новое"}
    fields = []
    for f in iter_field_defs(slug):
        tag = f.get("tag")
        if not tag:
            continue
        required = field_required_now(f, context=ctx)
        if include_important_optional:
            if not required and _is_skipped_optional_tag(str(tag)):
                continue
        else:
            if not required:
                continue
        if not include_universal and str(tag) in UNIVERSAL_TAGS:
            continue
        fields.append(f)
    path_parts = [p.strip() for p in (path or "").split(" / ") if p.strip()]
    top = path_parts[0] if path_parts else ""
    leaf = path_parts[-1] if path_parts else ""

    stock_raw = str(product.get("stock") or "").replace(",", ".").strip()
    try:
        stock_n = float(stock_raw) if stock_raw else None
    except ValueError:
        stock_n = None

    brand = (product.get("brand") or "").strip()
    brand_resolved = ""
    resolve_spare_part_numbers = None
    try:
        from app.avito_feed_converter import resolve_avito_brand, resolve_spare_part_numbers as _resolve_oem

        resolve_spare_part_numbers = _resolve_oem
        brand_resolved = resolve_avito_brand(brand) or ""
    except Exception:  # noqa: BLE001
        pass

    oem_suggested = (product.get("oem") or "").strip()
    if resolve_spare_part_numbers is not None:
        try:
            oem_val, _ = resolve_spare_part_numbers(
                {
                    "Параметр: Аналоги": product.get("analogs") or "",
                    "Параметр: OEM": product.get("oem") or "",
                    "Параметр: Номер детали OEM": product.get("oem") or "",
                    "Параметр: Артикул производителя": product.get("oem") or "",
                    "Артикул": product.get("article") or "",
                    "ID товара": product.get("id") or "",
                }
            )
            if oem_val:
                oem_suggested = oem_val
        except Exception:  # noqa: BLE001
            pass

    filled: list[dict[str, Any]] = []
    for field in fields:
        tag = field["tag"]
        values = list(field.get("values") or [])
        suggested = field.get("default")
        source = "default" if suggested else ""

        if tag == "Id":
            suggested = product.get("article") or product.get("id") or suggested
            source = "product"
        elif tag == "Title":
            suggested = (product.get("name") or "")[:50] or suggested
            source = "product"
        elif tag == "Price":
            suggested = product.get("price") or suggested
            source = "product"
        elif tag == "Category" and top:
            suggested = _match_select_value(top, values) or (values[0] if len(values) == 1 else top)
            source = "path"
        elif tag in {"GoodsSubType", "SparePartType", "TourismType", "ProductsType", "ProductType", "AccessoryType", "FastenersType"} and leaf:
            suggested = _match_select_value(leaf, values) or (values[0] if len(values) == 1 else leaf)
            source = "path"
        elif tag in {"GoodsType", "EquipmentType", "ProductType"} and len(path_parts) >= 2:
            # often second/third segment; prefer single catalog value
            if len(values) == 1:
                suggested = values[0]
                source = "schema"
            else:
                for part in reversed(path_parts[:-1]):
                    hit = _match_select_value(part, values)
                    if hit:
                        suggested = hit
                        source = "path"
                        break
        elif tag == "Brand":
            # For spare parts Condition=Новое: must be Avito catalog Brand.
            if brand_resolved:
                suggested = (
                    _match_select_value(brand_resolved, values)
                    if values
                    else brand_resolved
                )
                source = "product"
            elif brand:
                # When schema doesn't provide allowed Brand values (empty `values`),
                # fall back to CSV brand to keep UI auto-fill useful.
                if not values:
                    suggested = brand
                    source = "product"
                else:
                    suggested = _match_select_value(brand, values)
                    source = "product" if suggested else source
        elif tag == "OEM":
            if oem_suggested:
                suggested = oem_suggested
                source = "product"
        elif tag == "Condition":
            suggested = _match_select_value("Новое", values) or suggested or "Новое"
            source = "default"
        elif tag == "AdType":
            preferred = "Товар приобретен на продажу"
            suggested = _match_select_value(preferred, values) or suggested or (
                values[0] if values else preferred
            )
            source = "default"
        elif tag == "Availability" and stock_n is not None:
            preferred = "В наличии" if stock_n > 0 else "Под заказ"
            suggested = _match_select_value(preferred, values) or preferred
            source = "product"
        elif not suggested and len(values) == 1:
            suggested = values[0]
            source = "schema"

        filled.append(
            {
                **field,
                "required_now": required,
                "value": "" if suggested is None else str(suggested),
                "source": source,
            }
        )
    return filled


def fields_dict_from_rows(rows: list[dict[str, Any]]) -> dict[str, str]:
    return {
        str(row.get("tag") or "").strip(): str(row.get("value") or "").strip()
        for row in rows
        if str(row.get("tag") or "").strip() and str(row.get("value") or "").strip()
    }


def missing_required_tags(rows: list[dict[str, Any]]) -> list[str]:
    """Required taxonomy tags that still have empty values."""
    missing: list[str] = []
    for row in rows:
        tag = str(row.get("tag") or "").strip()
        if not tag:
            continue
        if not str(row.get("value") or "").strip():
            missing.append(tag)
    return missing


_OPTIONAL_SKIP_PREFIXES = (
    "Wholesale",
    "Discount",
    "Internet",
    "Calls",
    "Video",
    "Date",
    "Listing",
    "AdStatus",
    "Manager",
    "Contact",
    "Address",
    "Seller",
    "AvitoId",
    "Latitude",
    "Longitude",
    "Image",
    "Title",
    "Description",
    "Price",
    "Id",
    "Promo",
    "Delivery",
    "Return",
    "WeightFor",
    "LengthFor",
    "HeightFor",
    "WidthFor",
    "NDS",
)

# Optional taxonomy that is useful to surface in the product list.
_IMPORTANT_OPTIONAL_TAGS = frozenset(
    {
        "Brand",
        "OEM",
        "CompatibleCars",
        "Originality",
        "OriginalOEM",
        "OriginalVendor",
        "Availability",
        "TypeOfProduct",
        "KitConfiguration",
        "VendorCode",
        "ManufacturerCountry",
    }
)


def _is_skipped_optional_tag(tag: str) -> bool:
    if tag in UNIVERSAL_TAGS:
        return True
    return any(tag.startswith(prefix) for prefix in _OPTIONAL_SKIP_PREFIXES)


def analyze_mapping_gaps(
    *,
    path: str = "",
    slug: str = "",
    fields: dict[str, str] | None = None,
    product: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify mapping completeness and list missing required / optional tags.

    status:
      - unmapped: no category path
      - no_slug: path without slug
      - missing_required: required taxonomy empty
      - missing_optional: required ok, some useful optional empty
      - ok: required filled (optional may still be listed empty only if none)
    """
    path = (path or "").strip()
    slug = (slug or "").strip()
    fields = {
        str(k).strip(): str(v).strip()
        for k, v in (fields or {}).items()
        if str(k).strip() and str(v).strip()
    }
    empty: dict[str, Any] = {
        "status": "unmapped",
        "missing_required": [],
        "missing_optional": [],
        "path": path,
        "slug": slug,
    }
    if not path:
        return empty
    if not slug:
        return {
            **empty,
            "status": "no_slug",
            "missing_required": ["slug"],
        }

    # Prefer autofill from product so suggested required values count as filled.
    rows = autofill_fields(slug, product or {}, path=path, include_universal=False)
    for row in rows:
        tag = row["tag"]
        if fields.get(tag):
            row["value"] = fields[tag]

    context = {"Condition": "Новое", **fields}
    for row in rows:
        tag = row.get("tag") or ""
        val = str(row.get("value") or "").strip()
        if tag and val:
            context[tag] = val

    missing_req = missing_required_tags(rows)

    missing_opt: list[str] = []
    for field in iter_field_defs(slug):
        tag = str(field.get("tag") or "").strip()
        if tag not in _IMPORTANT_OPTIONAL_TAGS:
            continue
        if field_required_now(field, context=context):
            continue
        value = fields.get(tag) or ""
        if not value:
            for row in rows:
                if row.get("tag") == tag and str(row.get("value") or "").strip():
                    value = str(row["value"]).strip()
                    break
        if not value:
            missing_opt.append(tag)

    if missing_req:
        status = "missing_required"
    elif missing_opt:
        status = "missing_optional"
    else:
        status = "ok"

    return {
        "status": status,
        "missing_required": missing_req,
        "missing_optional": missing_opt,
        "path": path,
        "slug": slug,
    }


def is_mapping_complete(
    *,
    path: str,
    slug: str,
    fields: dict[str, str] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> bool:
    """True when category path/slug exist and every required taxonomy field is filled."""
    if rows is not None:
        if not (path or "").strip() or not (slug or "").strip():
            return False
        return not missing_required_tags(rows)
    report = analyze_mapping_gaps(path=path, slug=slug, fields=fields)
    return report["status"] in {"ok", "missing_optional"}


def build_complete_mapping(
    product: dict[str, Any],
    *,
    path: str,
    slug: str,
) -> dict[str, Any] | None:
    """Return {path, slug, fields} only if all required fields can be filled."""
    path = (path or "").strip()
    slug = (slug or "").strip()
    if not path or not slug:
        return None
    rows = autofill_fields(slug, product, path=path, include_universal=False)
    if missing_required_tags(rows):
        return None
    return {
        "path": path,
        "slug": slug,
        "fields": fields_dict_from_rows(rows),
        "rows": rows,
    }


def save_all_complete_from_suggestions(
    products: list[dict[str, Any]],
    catalog: list[dict[str, str]],
    *,
    skip_existing: bool = True,
    min_score: float = 40.0,
) -> dict[str, int]:
    """For every product with a strong local suggestion and full autofill — save mapping."""
    from app.gui.mapping_store import get_entry, load_mapping, save_mapping

    data = load_mapping()
    mappings = data.setdefault("mappings", {})
    saved = 0
    skipped = 0
    incomplete = 0
    for product in products:
        name = (product.get("name") or "").strip()
        if not name:
            skipped += 1
            continue
        existing = get_entry(name, data)
        if skip_existing and existing and existing.get("path") and existing.get("slug"):
            # Skip only if already complete; otherwise try again.
            if is_mapping_complete(
                path=existing.get("path") or "",
                slug=existing.get("slug") or "",
                fields=existing.get("fields") or {},
            ):
                skipped += 1
                continue

        suggestions = suggest_categories(catalog, product, limit=1)
        if not suggestions:
            incomplete += 1
            continue
        top = suggestions[0]
        if float(top.get("score") or 0) < min_score:
            incomplete += 1
            continue
        built = build_complete_mapping(
            product,
            path=top.get("label") or "",
            slug=top.get("slug") or "",
        )
        if not built:
            incomplete += 1
            continue
        mappings[name] = {
            "path": built["path"],
            "slug": built["slug"],
            "fields": built["fields"],
        }
        saved += 1
    if saved:
        save_mapping(data)
    return {"saved": saved, "skipped": skipped, "incomplete": incomplete}


def save_all_from_suggestions(
    products: list[dict[str, Any]],
    catalog: list[dict[str, str]],
    *,
    skip_existing: bool = True,
    min_score: float = 40.0,
) -> dict[str, int]:
    """Save strong local suggestions with whatever taxonomy fields are available."""
    from app.gui.mapping_store import get_entry, load_mapping, save_mapping

    data = load_mapping()
    mappings = data.setdefault("mappings", {})
    saved = 0
    skipped = 0
    incomplete = 0
    for product in products:
        name = (product.get("name") or "").strip()
        if not name:
            skipped += 1
            continue
        existing = get_entry(name, data)
        if existing and existing.get("path") and existing.get("slug"):
            path = str(existing.get("path") or "").strip()
            slug = str(existing.get("slug") or "").strip()
        else:
            suggestions = suggest_categories(catalog, product, limit=1)
            if not suggestions:
                incomplete += 1
                continue
            top = suggestions[0]
            if float(top.get("score") or 0) < min_score:
                incomplete += 1
                continue
            path = (top.get("label") or "").strip()
            slug = (top.get("slug") or "").strip()
        if not path or not slug:
            incomplete += 1
            continue
        rows = autofill_fields(
            slug,
            product,
            path=path,
            include_universal=False,
            include_important_optional=True,
        )
        new_fields = fields_dict_from_rows(rows)
        old_fields = (
            {
                str(k).strip(): str(v).strip()
                for k, v in ((existing or {}).get("fields") or {}).items()
                if str(k).strip() and str(v).strip()
            }
            if existing
            else {}
        )
        merged_fields = {**new_fields, **old_fields}
        if skip_existing and existing and existing.get("path") and existing.get("slug"):
            if (
                path == str(existing.get("path") or "").strip()
                and slug == str(existing.get("slug") or "").strip()
                and merged_fields == old_fields
            ):
                skipped += 1
                continue
        mappings[name] = {
            "path": path,
            "slug": slug,
            "fields": merged_fields,
        }
        saved += 1
    if saved:
        save_mapping(data)
    return {"saved": saved, "skipped": skipped, "incomplete": incomplete}
