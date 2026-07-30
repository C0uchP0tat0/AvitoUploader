"""Download Avito Autoload category tree (and optional node fields) to JSON."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.avito_autoload import AvitoAutoloadClient, AvitoAutoloadError


def _nested_children(node: dict) -> list[dict]:
    nested = node.get("nested") or []
    children: list[dict] = []
    if not isinstance(nested, list):
        return children
    for item in nested:
        if isinstance(item, dict):
            if "name" in item or "slug" in item or "nested" in item:
                children.append(item)
            else:
                for v in item.values():
                    if isinstance(v, list):
                        children.extend(x for x in v if isinstance(x, dict))
        elif isinstance(item, list):
            children.extend(x for x in item if isinstance(x, dict))
    return children


def _flatten_categories(nodes: list, path: list[str] | None = None) -> list[dict]:
    """Flatten nested category tree into rows with path / slug / name."""
    path = path or []
    rows: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        name = node.get("name") or ""
        slug = node.get("slug")
        children = _nested_children(node)
        current = path + ([name] if name else [])
        if slug:
            rows.append(
                {
                    "name": name,
                    "slug": slug,
                    "path": " / ".join(current),
                    "depth": len(current),
                    "is_leaf": not children,
                }
            )
        rows.extend(_flatten_categories(children, current))
    return rows


def _tree_nodes(tree: Any) -> list:
    if isinstance(tree, dict):
        nodes = tree.get("categories") or tree.get("data") or []
    elif isinstance(tree, list):
        nodes = tree
    else:
        nodes = []
    return nodes if isinstance(nodes, list) else []


def _fetch_one_fields(
    client: AvitoAutoloadClient,
    slug: str,
    out_dir: Path,
    *,
    skip_existing: bool,
    max_retries: int = 4,
) -> tuple[str, str, str]:
    """Returns (slug, status, detail). status: ok|skip|error."""
    path = out_dir / f"avito_fields_{slug}.json"
    if skip_existing and path.exists() and path.stat().st_size > 2:
        return slug, "skip", str(path)
    last_err = ""
    for attempt in range(max_retries):
        try:
            fields = client.get_user_docs_node_fields(slug)
            path.write_text(
                json.dumps(fields, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return slug, "ok", str(path)
        except AvitoAutoloadError as exc:
            last_err = f"{exc.status_code}: {exc}"
            if exc.status_code in {429, 500, 502, 503, 504}:
                time.sleep(1.5 * (attempt + 1))
                continue
            return slug, "error", last_err
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            time.sleep(1.0 * (attempt + 1))
    return slug, "error", last_err


def download_all_fields(
    client: AvitoAutoloadClient,
    slugs: list[str],
    out_dir: Path,
    *,
    workers: int = 6,
    skip_existing: bool = False,
    progress_cb: Any | None = None,
) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stats = {"ok": 0, "skip": 0, "error": 0}
    errors: list[tuple[str, str]] = []
    total = len(slugs)
    done = 0
    started = time.time()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(
                _fetch_one_fields,
                client,
                slug,
                out_dir,
                skip_existing=skip_existing,
            ): slug
            for slug in slugs
        }
        for fut in as_completed(futures):
            slug, status, detail = fut.result()
            stats[status] = stats.get(status, 0) + 1
            if status == "error":
                errors.append((slug, detail))
            done += 1
            if progress_cb is not None:
                try:
                    progress_cb(
                        done=done,
                        total=total,
                        slug=slug,
                        status=status,
                        stats=dict(stats),
                    )
                except Exception:  # noqa: BLE001
                    pass
            if done % 50 == 0 or done == total:
                elapsed = time.time() - started
                rate = done / elapsed if elapsed else 0
                print(
                    f"  fields {done}/{total} "
                    f"(ok={stats['ok']} skip={stats['skip']} err={stats['error']}) "
                    f"{rate:.1f}/s",
                    flush=True,
                )

    if errors:
        err_path = out_dir / "avito_fields_errors.json"
        err_path.write_text(
            json.dumps(
                [{"slug": s, "error": e} for s, e in errors],
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"Saved {len(errors)} field errors → {err_path}")
    return stats


def sync_avito_catalogs(
    client_id: str,
    client_secret: str,
    *,
    out_dir: Path | None = None,
    tree_path: Path | None = None,
    flat_path: Path | None = None,
    workers: int = 6,
    skip_existing: bool = True,
    leaves_only: bool = True,
    progress_cb: Any | None = None,
) -> dict[str, Any]:
    """Download category tree + avito_fields_{slug}.json for every leaf (or all nodes).

    progress_cb(phase, **kwargs) phases: auth|tree|fields|done
    """
    from app.paths import ROOT

    out = out_dir or (ROOT / "data")
    tree_out = tree_path or (out / "avito_categories_tree.json")
    flat_out = flat_path or (out / "avito_categories_flat.json")
    out.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb(phase="auth", message="Авторизация Avito…")
    client = AvitoAutoloadClient.from_client_credentials(client_id, client_secret)

    if progress_cb:
        progress_cb(phase="tree", message="Скачиваю дерево категорий…")
    tree = client.get_user_docs_tree()
    tree_out.write_text(
        json.dumps(tree, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    nodes = _tree_nodes(tree)
    flat = _flatten_categories(nodes)
    flat_out.write_text(
        json.dumps(flat, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    leaves = [r for r in flat if r.get("is_leaf")]
    if leaves_only:
        slugs = [r["slug"] for r in leaves if r.get("slug")]
    else:
        slugs = [r["slug"] for r in flat if r.get("slug")]

    if progress_cb:
        progress_cb(
            phase="fields_start",
            message=f"Скачиваю поля для {len(slugs)} категорий…",
            total=len(slugs),
            leaves=len(leaves),
            nodes=len(flat),
        )

    def _fields_progress(**kwargs: Any) -> None:
        if progress_cb:
            progress_cb(phase="fields", **kwargs)

    stats = download_all_fields(
        client,
        slugs,
        out,
        workers=workers,
        skip_existing=skip_existing,
        progress_cb=_fields_progress,
    )
    result = {
        "tree_path": str(tree_out),
        "flat_path": str(flat_out),
        "fields_dir": str(out),
        "nodes": len(flat),
        "leaves": len(leaves),
        "slugs": len(slugs),
        "stats": stats,
    }
    if progress_cb:
        progress_cb(phase="done", message="Готово", **result)
    return result


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Fetch Avito Autoload category docs")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("data/avito_categories_tree.json"),
        help="Where to save raw tree JSON",
    )
    parser.add_argument(
        "--flat",
        type=Path,
        default=Path("data/avito_categories_flat.json"),
        help="Where to save flattened slug list",
    )
    parser.add_argument(
        "--fields",
        type=str,
        default="",
        help="Optional node slug: also fetch /node/{slug}/fields",
    )
    parser.add_argument(
        "--all-fields",
        action="store_true",
        help="Fetch fields for every leaf category (or --all-nodes)",
    )
    parser.add_argument(
        "--all-nodes",
        action="store_true",
        help="With --all-fields: fetch fields for all nodes, not only leaves",
    )
    parser.add_argument(
        "--fields-dir",
        type=Path,
        default=Path("data"),
        help="Directory for avito_fields_*.json",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="Parallel downloads for --all-fields",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Do not re-download fields files that already exist",
    )
    parser.add_argument(
        "--search",
        type=str,
        default="",
        help="Filter flat list by substring (case-insensitive)",
    )
    args = parser.parse_args(argv)

    client_id = os.getenv("AVITO_CLIENT_ID", "").strip()
    client_secret = os.getenv("AVITO_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        print("AVITO_CLIENT_ID / AVITO_CLIENT_SECRET missing in .env", file=sys.stderr)
        return 1

    try:
        client = AvitoAutoloadClient.from_client_credentials(client_id, client_secret)
        print("Token OK, fetching category tree...")
        tree = client.get_user_docs_tree()
    except AvitoAutoloadError as exc:
        print(f"API error: {exc}", file=sys.stderr)
        if exc.response_body:
            print(exc.response_body[:1000], file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Auth/request failed: {exc}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(tree, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Saved raw tree → {args.output}")

    nodes = _tree_nodes(tree)
    flat = _flatten_categories(nodes)
    args.flat.write_text(
        json.dumps(flat, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    leaves = [r for r in flat if r.get("is_leaf")]
    print(f"Saved {len(flat)} nodes ({len(leaves)} leaves) → {args.flat}")

    if args.search:
        q = args.search.lower()
        hits = [r for r in flat if q in r["path"].lower() or q in (r["name"] or "").lower()]
        print(f"Search {args.search!r}: {len(hits)} hits")
        for r in hits[:40]:
            leaf = "leaf" if r.get("is_leaf") else "node"
            print(f"  [{leaf}] {r['slug']:40} {r['path']}")

    if args.fields:
        fields = client.get_user_docs_node_fields(args.fields)
        fields_path = args.fields_dir / f"avito_fields_{args.fields}.json"
        fields_path.parent.mkdir(parents=True, exist_ok=True)
        fields_path.write_text(
            json.dumps(fields, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Saved fields for {args.fields!r} → {fields_path}")

    if args.all_fields:
        if args.all_nodes:
            slugs = [r["slug"] for r in flat if r.get("slug")]
            print(f"Downloading fields for ALL {len(slugs)} nodes...")
        else:
            slugs = [r["slug"] for r in leaves if r.get("slug")]
            print(f"Downloading fields for {len(slugs)} leaf nodes...")
        stats = download_all_fields(
            client,
            slugs,
            args.fields_dir,
            workers=args.workers,
            skip_existing=args.skip_existing,
        )
        print(
            f"Done fields: ok={stats.get('ok', 0)} "
            f"skip={stats.get('skip', 0)} error={stats.get('error', 0)}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
