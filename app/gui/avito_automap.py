"""Async Avito browser automap: search by title → breadcrumbs → local category."""
from __future__ import annotations

import asyncio
import random
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote_plus

import zendriver as zd

from app.gui.category_assist import build_complete_mapping
from app.gui.geetest_solver import GeetestCaptchaSolver
from app.gui.mapping_store import set_category

LogFn = Callable[[str], None]
ProgressFn = Callable[[dict[str, Any]], None]

PAGE_USABLE_JS = """
(() => {
  const text = (document.body && (document.body.innerText || document.body.textContent)) || "";
  if (/Доступ ограничен|проблема с IP|Что не так с IP|очень много запросов|geetest/i.test(text)) {
    return true;
  }
  if (document.querySelector(
    '[data-marker="item"], [data-marker="catalog-serp"], a[data-marker="item-title"], '
    + '[data-marker="item-view/title-info"], h1[itemprop="name"], '
    + '[data-marker="breadcrumbs"]'
  )) {
    return true;
  }
  return document.readyState === "complete";
})()
"""

EXTRACT_SEARCH_JS = """
(() => {
  const items = [];
  const seen = new Set();
  const push = (href, title) => {
    if (!href || !href.includes("avito.ru")) return;
    if (/\\/(brands|business|jobs|magazine)\\//i.test(href)) return;
    if (!/_\\d+(\\/)?(\\?|$)/.test(href) && !/\\/\\d+$/.test(href.split("?")[0])) return;
    const clean = href.split("?")[0];
    if (seen.has(clean)) return;
    seen.add(clean);
    items.push({
      url: clean,
      title: (title || "").replace(/\\s+/g, " ").trim(),
    });
  };
  const sels = [
    'a[data-marker="item-title"]',
    '[data-marker="item"] a[itemprop="url"]',
    '[data-marker="catalog-serp"] a[data-marker="item-title"]',
    '[data-marker="item"] a[href*="_"]',
  ];
  for (const sel of sels) {
    for (const a of document.querySelectorAll(sel)) {
      const href = a.href || a.getAttribute("href") || "";
      const title = a.getAttribute("title") || a.textContent || "";
      push(href, title);
      if (items.length >= 10) return items;
    }
  }
  return items;
})()
"""

EXTRACT_BREADCRUMBS_JS = """
(() => {
  const clean = (s) => (s || "").replace(/\\s+/g, " ").trim();
  // 1) JSON-LD
  for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
    let data;
    try { data = JSON.parse(script.textContent); } catch (_) { continue; }
    const list = Array.isArray(data) ? data : [data];
    for (const entry of list) {
      if (entry && entry["@type"] === "BreadcrumbList" && Array.isArray(entry.itemListElement)) {
        const names = entry.itemListElement
          .map((el) => clean(el && (el.name || (el.item && (el.item.name || "")))))
          .filter(Boolean);
        if (names.length) return names;
      }
    }
  }
  // 2) DOM
  const crumbs = [];
  const nodes = document.querySelectorAll(
    '[data-marker="breadcrumbs"] a, nav[aria-label="breadcrumb"] a, [class*="breadcrumbs"] a'
  );
  for (const node of nodes) {
    const text = clean(node.textContent);
    if (text && text !== "…" && text !== "...") crumbs.push(text);
  }
  return crumbs;
})()
"""

_LOCATION_RE = re.compile(
    r"(област|край|республик|округ|район|город|пос[её]лок|село|"
    r"москва|санкт-петербург|спб|екатеринбург|новосибирск|казань|"
    r"нижний новгород|челябинск|самара|омск|ростов|уфа|красноярск|"
    r"воронеж|пермь|волгоград|краснодар|саратов|тюмень|тольятти|"
    r"ижевск|барнаул|ульяновск|иркутск|хабаровск|ярославль|"
    r"владивосток|махачкала|томск|оренбург|кемерово|новокузнецк|"
    r"рязань|астрахань|пенза|липецк|киров|чебоксары|калининград|"
    r"тула|курск|сочи|ставрополь|улан-удэ|тверь|магнитогорск|"
    r"иваново|брянск|белгород|сургут|владимир|архангельск|"
    r"чита|смоленск|калуга|чита|симферополь|севастополь|"
    r"ингушетия|дагестан|чечня|мордовия|чувашия|якутия)",
    re.I,
)


def _norm(text: str) -> str:
    text = (text or "").casefold().replace("\xa0", " ")
    text = re.sub(r"[^\w\s/+-]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def clean_breadcrumbs(crumbs: list[str]) -> list[str]:
    out: list[str] = []
    for crumb in crumbs:
        c = (crumb or "").strip()
        if not c:
            continue
        if c.casefold() in {"авито", "avito"}:
            continue
        if _LOCATION_RE.search(c):
            continue
        out.append(c)
    return out


def match_breadcrumbs_to_catalog(
    crumbs: list[str],
    catalog: list[dict[str, str]],
) -> dict[str, Any] | None:
    cleaned = clean_breadcrumbs(crumbs)
    if not cleaned:
        return None
    leaf = cleaned[-1]
    leaf_n = _norm(leaf)
    scored: list[tuple[float, dict[str, str]]] = []
    for item in catalog:
        name_n = _norm(item.get("name") or "")
        path_n = _norm(item.get("label") or "")
        if not name_n:
            continue
        score = 0.0
        if name_n == leaf_n:
            score += 50.0
        elif leaf_n in name_n or name_n in leaf_n:
            score += 30.0
        else:
            continue
        for part in cleaned[:-1]:
            pn = _norm(part)
            if pn and pn in path_n:
                score += 8.0
        scored.append((score, item))
    if not scored:
        # Fallback: only leaf name soft search in catalog names.
        for item in catalog:
            name_n = _norm(item.get("name") or "")
            if not name_n or len(leaf_n) < 4:
                continue
            if leaf_n[:5] == name_n[:5] or leaf_n in name_n or name_n in leaf_n:
                scored.append((15.0 + min(len(name_n), 30) * 0.2, item))
    if not scored:
        return None
    scored.sort(key=lambda x: (-x[0], -len(x[1].get("name") or "")))
    best = scored[0][1]
    return {
        "path": best.get("label") or "",
        "slug": best.get("slug") or "",
        "name": best.get("name") or "",
        "score": round(scored[0][0], 2),
        "breadcrumbs": cleaned,
        "raw_breadcrumbs": crumbs,
    }


@dataclass
class AutomapStats:
    total: int = 0
    done: int = 0
    ok: int = 0
    fail: int = 0
    skipped: int = 0


@dataclass
class AutomapSession:
    stop: threading.Event = field(default_factory=threading.Event)
    stats: AutomapStats = field(default_factory=AutomapStats)
    _loop: asyncio.AbstractEventLoop | None = None
    _task: asyncio.Task | None = None

    def request_stop(self) -> None:
        self.stop.set()
        if self._loop and self._task and not self._task.done():
            self._loop.call_soon_threadsafe(self._task.cancel)

    def is_stopped(self) -> bool:
        return self.stop.is_set()


async def wait_page_usable(page: zd.Tab, timeout: float = 20.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        try:
            if await page.evaluate(PAGE_USABLE_JS):
                return True
        except Exception:
            pass
        await asyncio.sleep(0.35)
    return False


async def page_has_access_restriction(page: zd.Tab) -> bool:
    try:
        content = await page.get_content()
    except Exception:
        return False
    markers = (
        "Доступ ограничен",
        "проблема с IP",
        "Что не так с IP",
        "очень много запросов",
    )
    return any(m in content for m in markers)


async def page_has_captcha(page: zd.Tab) -> bool:
    try:
        el = await page.query_selector(
            "div[class^='geetest_bg'], iframe[src^='https://newassets.hcaptcha.com']"
        )
        return el is not None
    except Exception:
        return False


async def click_continue_button(page: zd.Tab) -> bool:
    selectors = [
        'button[data-marker="firewall-continue"]',
        'button:has-text("Продолжить")',
        'a:has-text("Продолжить")',
    ]
    for sel in selectors:
        try:
            btn = await page.query_selector(sel)
            if btn:
                await btn.click()
                await asyncio.sleep(1.5)
                return True
        except Exception:
            continue
    # JS fallback
    try:
        clicked = await page.evaluate(
            """
(() => {
  const nodes = Array.from(document.querySelectorAll("button, a"));
  const btn = nodes.find(n => /продолжить/i.test((n.textContent || "").trim()));
  if (!btn) return false;
  btn.click();
  return true;
})()
"""
        )
        if clicked:
            await asyncio.sleep(1.5)
            return True
    except Exception:
        pass
    return False


async def handle_protection(page: zd.Tab, log: LogFn, label: str) -> zd.Tab:
    for attempt in range(9):
        if await page_has_captcha(page):
            log(f"{label} капча — решаю ({attempt + 1}/9)")
            ok = await GeetestCaptchaSolver.solve_captcha(page)
            log(f"{label} капча: {'ok' if ok else 'fail'}")
            await asyncio.sleep(1.5)
        if await page_has_access_restriction(page):
            log(f"{label} экран ограничения — жму «Продолжить»")
            await click_continue_button(page)
            await wait_page_usable(page, timeout=15.0)
            continue
        break
    return page


async def open_url(
    browser: zd.Browser,
    url: str,
    tab: zd.Tab | None,
    log: LogFn,
    label: str,
) -> zd.Tab:
    if tab is not None:
        try:
            await tab.get(url)
            page = tab
        except Exception as exc:
            log(f"{label} navigate fail ({exc}) — new tab")
            page = await browser.get(url, new_tab=True)
    else:
        page = await browser.get(url)
    await wait_page_usable(page, timeout=20.0)
    page = await handle_protection(page, log, label)
    await asyncio.sleep(random.uniform(0.8, 1.6))
    return page


def search_url(query: str) -> str:
    return f"https://www.avito.ru/all?q={quote_plus(query)}"


_STOPWORDS = frozenset(
    {
        "для",
        "и",
        "с",
        "на",
        "в",
        "из",
        "от",
        "до",
        "по",
        "под",
        "без",
        "или",
        "над",
        "при",
        "к",
        "ко",
        "со",
        "об",
        "the",
        "for",
        "and",
        "with",
        "of",
        "to",
        "шт",
        "компл",
        "комплект",
        "набор",
        "уп",
        "упак",
        "арт",
        "art",
        "мм",
        "mm",
        "см",
        "cm",
        "кг",
        "kg",
        "вт",
        "шт.",
    }
)

# Dimension / fitment / power noise: 5x165.1, 8xR16, d125, ET-24, 0,095, 80мм, 20W, 6PK2153
_SPEC_TOKEN_RE = re.compile(
    r"(?:"
    r"\d+[xх]\d+(?:[.,]\d+)?"  # 5x165 / 5x165.1
    r"|[0-9]+[xх]r[0-9]+"  # 8xR16
    r"|d\d{2,4}"  # d125 / d110
    r"|et[+\-]?\d{1,3}"  # ET-24 / ET19
    r"|\d+(?:[.,]\d+)?\s?(?:мм|mm|см|cm|м|m|кг|kg|г|g|л|l|вт|w|в|v|а|a|шт|мбит/?с?)"
    r"|\d+(?:[.,]\d+)+"  # 0,095 / 22.2
    r"|r\d{2}"  # R13 / R15 / R16 as standalone
    r"|ip\d{2}"  # IP44
    r"|cat\d\w*"  # CAT5e — keep? actually useful for cables; don't treat as drop-only alone
    r")$",
    re.I,
)

_SKU_RE = re.compile(
    r"^(?:"
    r"[a-z]{1,6}\d{3,}[a-z0-9\-]*"  # GIJ06018, GIE37186, SB-MS6060
    r"|\d{2,}[\-_]\d{2,}(?:[\-_]\d+)*"  # 01-0043-3
    r"|[a-z]{2,}\d{2,}[a-z]*\d*"  # SE1117, EWT4500
    r"|\d{4,}"  # bare long numbers / years-ish SKUs
    r")$",
    re.I,
)

_ART_TAIL_RE = re.compile(
    r"(?i)(?:\s*[,;|]\s*)?(?:арт\.?\s*:?\s*|art\.?\s*:?\s*).*$"
)
_PAREN_RE = re.compile(r"[\(\[\{][^\)\]\}]{0,80}[\)\]\}]")
_SLASH_CAR_LIST_RE = re.compile(r"(?<=\w)\s*/\s*(?=\w)")  # Focus / Elantra noise → space


def _tokenize(text: str) -> list[str]:
    text = (text or "").replace("\xa0", " ")
    text = re.sub(r"[«»\"'`]", " ", text)
    text = re.sub(r"[,;|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return [t for t in text.split(" ") if t]


def _is_spec_token(token: str) -> bool:
    t = token.strip(".,;:()[]{}+-")
    if not t:
        return True
    # Pure number
    if re.fullmatch(r"\d+(?:[.,]\d+)?", t):
        return True
    # Number glued to unit without space: 80мм, 20W, 10мм
    if re.fullmatch(
        r"\d+(?:[.,]\d+)?(?:мм|mm|см|cm|м|кг|kg|вт|w|в|v|шт|л)",
        t,
        flags=re.I,
    ):
        return True
    if _SPEC_TOKEN_RE.fullmatch(t):
        # Keep CAT* — useful product class for cables
        if t.casefold().startswith("cat"):
            return False
        return True
    return False


def _is_sku_token(token: str) -> bool:
    t = token.strip(".,;:()[]{}")
    if not t or len(t) < 4:
        return False
    if _SKU_RE.fullmatch(t):
        return True
    # Mixed alnum codes like A0702029 / GL-MC-UTPF...
    letters = sum(ch.isalpha() for ch in t)
    digits = sum(ch.isdigit() for ch in t)
    if letters and digits and len(t) >= 6 and digits >= 3:
        return True
    return False


def _keep_token(token: str, *, drop_sku: bool, drop_spec: bool) -> bool:
    raw = token.strip()
    if not raw:
        return False
    bare = raw.strip(".,;:()[]{}«»\"'`")
    if len(bare) < 2:
        return False
    if bare.casefold() in _STOPWORDS:
        return False
    if drop_spec and _is_spec_token(bare):
        return False
    if drop_sku and _is_sku_token(bare):
        return False
    return True


def _join_tokens(tokens: list[str], limit: int | None = None) -> str:
    if limit is not None:
        tokens = tokens[:limit]
    return " ".join(tokens).strip()


def clean_search_title(name: str) -> str:
    """Universal cleanup: cut Арт. tail, flatten slashes, squeeze spaces."""
    text = (name or "").replace("\xa0", " ").strip()
    text = _ART_TAIL_RE.sub("", text)
    text = _SLASH_CAR_LIST_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;|-")
    return text


def simplify_search_query(name: str) -> str:
    """Softer query: no parentheses, no SKU/specs/digits-as-tokens, keep words ≥2."""
    text = clean_search_title(name)
    text = _PAREN_RE.sub(" ", text)
    text = re.sub(r"[()\[\]{}]", " ", text)
    tokens = [
        t
        for t in _tokenize(text)
        if _keep_token(t, drop_sku=True, drop_spec=True)
    ]
    return _join_tokens(tokens)


def keyword_search_query(name: str, max_tokens: int = 6) -> str:
    """Core product words: Cyrillic type + Latin brand-like, without noise."""
    text = clean_search_title(name)
    text = _PAREN_RE.sub(" ", text)
    kept: list[str] = []
    for t in _tokenize(text):
        if not _keep_token(t, drop_sku=True, drop_spec=True):
            continue
        bare = t.strip(".,;:()[]{}")
        has_cyr = bool(re.search(r"[а-яёА-ЯЁ]", bare))
        has_lat = bool(re.search(r"[a-zA-Z]", bare))
        digits = sum(ch.isdigit() for ch in bare)
        if has_cyr and len(bare) >= 3:
            kept.append(bare)
        elif has_lat and digits == 0 and len(bare) >= 2:
            kept.append(bare)
        elif has_lat and digits <= 2 and len(bare) <= 8:
            # short model marks: CAT5e, H.265-ish tokens already split
            kept.append(bare)
        elif has_lat and has_cyr:
            kept.append(bare)
        if len(kept) >= max_tokens:
            break
    return _join_tokens(kept)


def _prefix_query(name: str, limit: int = 60) -> str:
    """First N chars of a long title, cut on a word boundary when possible."""
    text = re.sub(r"\s+", " ", (name or "").strip())
    if len(text) <= limit:
        return ""
    chunk = text[:limit].rstrip(" ,;|-/")
    # Prefer not ending mid-word if the next char in original is a letter/digit
    if len(text) > limit and text[limit].isalnum() and " " in chunk:
        chunk = chunk.rsplit(" ", 1)[0].rstrip(" ,;|-/")
    return chunk.strip()


def build_search_queries(name: str) -> list[str]:
    """Ordered unique search variants: original → cleaned → soft → keywords → prefix60."""
    raw = (name or "").strip()
    if not raw:
        return []
    variants = [
        raw,
        clean_search_title(raw),
        simplify_search_query(raw),
        keyword_search_query(raw, max_tokens=6),
        keyword_search_query(raw, max_tokens=4),
        _prefix_query(raw, 60),  # last resort for long titles
    ]
    out: list[str] = []
    seen: set[str] = set()
    for q in variants:
        q = re.sub(r"\s+", " ", (q or "").strip())
        if len(q) < 3:
            continue
        key = q.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(q[:120])
    return out


def _significant_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for t in _tokenize(clean_search_title(text)):
        bare = t.strip(".,;:()[]{}«»\"'`").casefold()
        if len(bare) < 3:
            continue
        if bare in _STOPWORDS:
            continue
        if _is_spec_token(bare) or _is_sku_token(bare):
            continue
        tokens.add(bare)
    return tokens


def _tokens_soft_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < 4 or len(b) < 4:
        return False
    if a in b or b in a:
        return True
    # Russian morphology light stem: диск/диски, фара/фары
    return a[:4] == b[:4] and abs(len(a) - len(b)) <= 3


def score_result_title(query: str, title: str) -> float:
    """How well a SERP title matches our product query (token overlap)."""
    q = list(_significant_tokens(query))
    t = list(_significant_tokens(title))
    if not q or not t:
        head = (query or "").split()[:1]
        if head and head[0].casefold() in (title or "").casefold():
            return 0.15
        return 0.0
    matched = 0
    for qt in q:
        if any(_tokens_soft_match(qt, tt) for tt in t):
            matched += 1
    recall = matched / max(len(q), 1)
    # Approximate precision via reverse soft matches
    matched_t = 0
    for tt in t:
        if any(_tokens_soft_match(tt, qt) for qt in q):
            matched_t += 1
    precision = matched_t / max(len(t), 1)
    score = recall * 0.75 + precision * 0.25
    q_tokens = [
        x.casefold()
        for x in _tokenize(simplify_search_query(query) or query)
        if len(x) >= 3
    ]
    if q_tokens and any(_tokens_soft_match(q_tokens[0], tt) for tt in t):
        score += 0.2
    return round(min(score, 1.0), 4)


def rank_search_hits(
    query: str,
    hits: list[dict[str, str]],
    *,
    min_score: float = 0.22,
) -> list[dict[str, str]]:
    ranked: list[tuple[float, dict[str, str]]] = []
    for hit in hits:
        url = (hit.get("url") or "").strip()
        if not url:
            continue
        title = hit.get("title") or ""
        sc = score_result_title(query, title)
        ranked.append((sc, {"url": url, "title": title, "score": str(sc)}))
    ranked.sort(key=lambda x: -x[0])
    good = [h for sc, h in ranked if sc >= min_score]
    if good:
        return good
    # If nothing passes threshold, still try best 2 (better than random first)
    return [h for _, h in ranked[:2]]


async def _extract_search_hits(page: zd.Tab, log: LogFn, label: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    try:
        raw = await page.evaluate(EXTRACT_SEARCH_JS) or []
        for item in raw:
            if isinstance(item, dict):
                hits.append(
                    {
                        "url": str(item.get("url") or ""),
                        "title": str(item.get("title") or ""),
                    }
                )
            elif isinstance(item, str):
                hits.append({"url": item, "title": ""})
    except Exception as exc:
        log(f"{label} search parse error: {exc}")
    if hits:
        return hits
    try:
        await page.reload()
        await wait_page_usable(page, timeout=15.0)
        page = await handle_protection(page, log, label)
        raw = await page.evaluate(EXTRACT_SEARCH_JS) or []
        for item in raw:
            if isinstance(item, dict):
                hits.append(
                    {
                        "url": str(item.get("url") or ""),
                        "title": str(item.get("title") or ""),
                    }
                )
            elif isinstance(item, str):
                hits.append({"url": item, "title": ""})
    except Exception:
        hits = []
    return hits


async def resolve_category_for_product(
    browser: zd.Browser,
    product: dict[str, Any],
    catalog: list[dict[str, str]],
    tab: zd.Tab | None,
    log: LogFn,
    worker_id: int,
) -> tuple[dict[str, Any] | None, zd.Tab, str]:
    name = (product.get("name") or "").strip()
    label = f"[br{worker_id}]"
    if not name:
        return None, tab or await browser.get("about:blank"), "empty name"

    queries = build_search_queries(name)
    page = tab
    last_unmatched: dict[str, Any] | None = None
    tried_urls: set[str] = set()

    for qi, query in enumerate(queries):
        if qi > 0:
            log(f"{label} повтор поиска ({qi + 1}/{len(queries)}): {query[:80]}")

        page = await open_url(browser, search_url(query), page, log, label)
        hits = await _extract_search_hits(page, log, label)
        ranked = rank_search_hits(query, hits, min_score=0.22)
        if not ranked:
            continue

        # Try up to 3 best listings for this query before next query variant.
        for hit in ranked[:3]:
            item_url = hit["url"]
            if item_url in tried_urls:
                continue
            tried_urls.add(item_url)
            hit_title = hit.get("title") or ""
            hit_score = hit.get("score") or ""
            if hit_title:
                log(
                    f"{label} открываю (score={hit_score}): {hit_title[:70]}"
                )
            else:
                log(f"{label} открываю объявление: {item_url}")
            page = await open_url(browser, item_url, page, log, label)
            try:
                crumbs = await page.evaluate(EXTRACT_BREADCRUMBS_JS) or []
            except Exception as exc:
                log(f"{label} breadcrumbs error: {exc}")
                continue
            if not crumbs:
                log(f"{label} empty breadcrumbs — следующий результат")
                continue
            matched = match_breadcrumbs_to_catalog(list(crumbs), catalog)
            if matched:
                return matched, page, "ok"
            last_unmatched = {
                "path": " / ".join(clean_breadcrumbs(list(crumbs))),
                "slug": "",
                "name": "",
                "score": 0,
                "breadcrumbs": clean_breadcrumbs(list(crumbs)),
                "raw_breadcrumbs": list(crumbs),
                "unmatched": True,
            }
            log(
                f"{label} unmatched → {last_unmatched['path'][:80] or '—'}; пробую дальше"
            )

    if last_unmatched:
        return last_unmatched, page or await browser.get("about:blank"), "unmatched breadcrumbs"
    return None, page or await browser.get("about:blank"), "no search results"


async def worker(
    worker_id: int,
    queue: asyncio.Queue,
    session: AutomapSession,
    catalog: list[dict[str, str]],
    headless: bool,
    log: LogFn,
    on_result: ProgressFn,
) -> None:
    label = f"[br{worker_id}]"
    browser = None
    tab = None
    try:
        log(f"{label} стартую браузер…")
        browser = await zd.start(
            browser_args=[
                "--window-size=1280,900",
                f"--window-position={40 + worker_id * 30},{40 + worker_id * 20}",
                "--no-first-run",
            ],
            headless=headless,
            no_sandbox=True,
        )
        log(f"{label} браузер готов")
        while not session.is_stopped():
            try:
                product = queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            name = (product.get("name") or "").strip()
            article = product.get("article") or ""
            log(f"{label} ищу: {name[:80]}")
            try:
                matched, tab, status = await resolve_category_for_product(
                    browser, product, catalog, tab, log, worker_id
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                matched, status = None, str(exc)
            session.stats.done += 1
            if matched and matched.get("path") and not matched.get("unmatched"):
                fields = {}
                slug = matched.get("slug") or ""
                path = matched["path"]
                built = None
                if slug:
                    built = build_complete_mapping(product, path=path, slug=slug)
                if built:
                    set_category(
                        name,
                        built["path"],
                        slug=built["slug"],
                        fields=built["fields"],
                    )
                    session.stats.ok += 1
                    on_result(
                        {
                            "ok": True,
                            "name": name,
                            "article": article,
                            "path": built["path"],
                            "slug": built["slug"],
                            "status": "saved complete",
                            "worker": worker_id,
                        }
                    )
                    log(f"{label} OK (полное) → {built['path']}")
                else:
                    # Category found but required fields incomplete → manual mapping.
                    session.stats.fail += 1
                    on_result(
                        {
                            "ok": False,
                            "name": name,
                            "article": article,
                            "path": path,
                            "slug": slug,
                            "status": "incomplete fields → manual",
                            "worker": worker_id,
                        }
                    )
                    log(
                        f"{label} PARTIAL (поля неполные, на ручной) → {path}"
                    )
            else:
                session.stats.fail += 1
                path = (matched or {}).get("path") or ""
                on_result(
                    {
                        "ok": False,
                        "name": name,
                        "article": article,
                        "path": path,
                        "slug": "",
                        "status": status,
                        "worker": worker_id,
                    }
                )
                log(f"{label} FAIL ({status}) {name[:60]}")
            await asyncio.sleep(random.uniform(0.6, 1.4))
    finally:
        if browser is not None:
            try:
                await browser.stop()
            except Exception:
                pass
            log(f"{label} браузер закрыт")


async def run_automap(
    products: list[dict[str, Any]],
    catalog: list[dict[str, str]],
    *,
    browsers: int = 5,
    headless: bool = False,
    session: AutomapSession | None = None,
    log: LogFn | None = None,
    on_result: ProgressFn | None = None,
) -> AutomapStats:
    session = session or AutomapSession()
    log = log or (lambda msg: print(msg, flush=True))
    on_result = on_result or (lambda _payload: None)
    session.stats = AutomapStats(total=len(products))
    queue: asyncio.Queue = asyncio.Queue()
    for product in products:
        await queue.put(product)

    n = max(1, min(browsers, len(products) or 1))
    log(f"Автомаппинг: товаров={len(products)}, браузеров={n}, headless={headless}")
    workers = [
        asyncio.create_task(
            worker(i + 1, queue, session, catalog, headless, log, on_result)
        )
        for i in range(n)
    ]
    session._task = asyncio.current_task()
    session._loop = asyncio.get_running_loop()
    try:
        await asyncio.gather(*workers)
    except asyncio.CancelledError:
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        log("Автомаппинг остановлен")
    log(
        f"Готово: ok={session.stats.ok} fail={session.stats.fail} "
        f"done={session.stats.done}/{session.stats.total}"
    )
    return session.stats


def start_automap_thread(
    products: list[dict[str, Any]],
    catalog: list[dict[str, str]],
    *,
    browsers: int = 5,
    headless: bool = False,
    session: AutomapSession,
    log: LogFn,
    on_result: ProgressFn,
    on_done: Callable[[AutomapStats], None] | None = None,
) -> threading.Thread:
    def _target() -> None:
        try:
            stats = asyncio.run(
                run_automap(
                    products,
                    catalog,
                    browsers=browsers,
                    headless=headless,
                    session=session,
                    log=log,
                    on_result=on_result,
                )
            )
        except Exception as exc:  # noqa: BLE001
            log(f"Критическая ошибка автомаппинга: {exc}")
            stats = session.stats
        if on_done:
            on_done(stats)

    thread = threading.Thread(target=_target, name="avito-automap", daemon=True)
    thread.start()
    return thread
