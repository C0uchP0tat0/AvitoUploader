"""Official Avito API client (Messenger + Core)."""
from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

_AVITO_BASE = "https://api.avito.ru"

# Disk cache for downloaded+converted images (avoids re-downloading
# the same Ozon WEBP photo and re-converting to JPEG on every send).
_PHOTO_CACHE_DIR = Path(__file__).parent.parent / "data" / "photo_cache"

_RETRY_STATUS = {429, 500, 502, 503, 504}
_RETRY_BACKOFF = [1.0, 2.0, 4.0, 8.0]


class AvitoApiError(Exception):
    def __init__(self, message: str, status_code: int = 0, response_body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class AvitoAuthError(AvitoApiError):
    pass


class AvitoRateLimitError(AvitoApiError):
    pass


@dataclass(frozen=True, slots=True)
class Message:
    id: str
    author_id: int
    created: str
    text: str
    direction: str  # "in" | "out"
    message_type: str


@dataclass(frozen=True, slots=True)
class Chat:
    id: str
    context_type: str  # "item" | ...
    context_id: int
    title: str
    unread_counter: int
    last_message_text: str
    updated: str
    users: List[Dict[str, Any]]
    item_url: str = ""
    price_string: str = ""  # human-readable price from chat context, e.g. "50 399 ₽"


@dataclass(frozen=True, slots=True)
class UserInfo:
    id: int
    name: str
    email: Optional[str]


class AvitoApiClient:
    def __init__(
        self,
        token: str,
        timeout: float = 30.0,
        client_id: str = "",
        client_secret: str = "",
        refresh_token: str = "",
        on_token_refresh: Any | None = None,
    ) -> None:
        self._token = token
        self._timeout = httpx.Timeout(timeout)
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._user_id: Optional[int] = None
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._on_token_refresh = on_token_refresh

    def _update_token(self, new_token: str) -> None:
        self._token = new_token
        self._headers["Authorization"] = f"Bearer {new_token}"

    async def _try_refresh_token(self) -> bool:
        """Attempt to obtain a fresh token. Return True on success.

        Strategy:
        1. If a refresh_token is available, try refresh_access_token.
        2. Otherwise (or if refresh failed), fall back to
           client_credentials — this requires only client_id + client_secret
           and works for the bot owner's own account without a browser.
        """
        if not self._client_id or not self._client_secret:
            return False
        try:
            import app.avito_oauth as oauth
            data: dict[str, Any] | None = None
            if self._refresh_token:
                try:
                    data = oauth.refresh_access_token(
                        self._refresh_token,
                        self._client_id,
                        self._client_secret,
                    )
                except Exception as exc:
                    print(f"[AVITO] refresh_token failed, falling back to client_credentials: {exc}")
                    data = None
            if data is None:
                data = oauth.get_client_credentials_token(
                    self._client_id,
                    self._client_secret,
                )
            self._update_token(data["access_token"])
            self._refresh_token = data.get("refresh_token", self._refresh_token)
            if self._on_token_refresh:
                self._on_token_refresh(data)
            print("[AVITO] Token refreshed successfully.")
            return True
        except Exception as exc:
            print(f"[AVITO] Token refresh failed: {exc}")
            return False

    async def refresh_token_proactively(self) -> bool:
        """Proactively obtain a fresh token (no 401 required).

        Used by the background refresh task in BotEngine to keep the token
        valid during long-running (24/7) sessions. Returns True on success.
        """
        return await self._try_refresh_token()

    async def _request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> Any:
        url = f"{_AVITO_BASE}{path}"
        last_exc: Optional[Exception] = None
        _refresh_attempted = False

        for attempt, delay in enumerate(_RETRY_BACKOFF, start=1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout, headers=self._headers) as client:
                    resp = await client.request(method, url, **kwargs)
                if resp.status_code == 401:
                    if not _refresh_attempted:
                        _refresh_attempted = True
                        if await self._try_refresh_token():
                            continue  # retry once with new token
                    raise AvitoAuthError("Invalid or expired token", 401, resp.text)
                if resp.status_code == 429:
                    raise AvitoRateLimitError("Rate limit exceeded", 429, resp.text)
                if resp.status_code >= 400:
                    body = resp.text[:500]
                    raise AvitoApiError(
                        f"Avito API error {resp.status_code}: {body}", resp.status_code, resp.text
                    )
                if resp.status_code == 204:
                    return None
                try:
                    return resp.json()
                except Exception:
                    return resp.text
            except (AvitoRateLimitError, httpx.NetworkError, httpx.TimeoutException) as exc:
                last_exc = exc
                print(f"[AVITO] attempt {attempt} failed ({exc}), retrying in {delay}s...")
                await asyncio.sleep(delay)
            except AvitoApiError as exc:
                if exc.status_code in _RETRY_STATUS:
                    last_exc = exc
                    print(f"[AVITO] attempt {attempt} failed ({exc.status_code}), retrying in {delay}s...")
                    await asyncio.sleep(delay)
                else:
                    raise

        if last_exc:
            raise last_exc
        return None

    async def get_user_info(self) -> UserInfo:
        data = await self._request("GET", "/core/v1/accounts/self")
        user = data or {}
        self._user_id = user.get("id")
        return UserInfo(
            id=user.get("id", 0),
            name=user.get("name", ""),
            email=user.get("email"),
        )

    async def _ensure_user_id(self) -> int:
        if self._user_id is None:
            await self.get_user_info()
        if self._user_id is None:
            raise AvitoApiError("Unable to determine user_id")
        return self._user_id

    async def get_chats(
        self,
        unread_only: bool = False,
        offset: int = 0,
        limit: int = 100,
    ) -> List[Chat]:
        user_id = await self._ensure_user_id()
        params: Dict[str, Any] = {"offset": offset, "limit": limit}
        if unread_only:
            params["unread_only"] = "true"
        data = await self._request(
            "GET", f"/messenger/v2/accounts/{user_id}/chats", params=params
        )
        chats: List[Chat] = []
        for raw in data.get("chats", []):
            chats.append(self._parse_chat(raw))
        return chats

    async def get_all_chats(self, max_pages: int = 50) -> List[Chat]:
        """Paginate through all chats."""
        all_chats: List[Chat] = []
        offset = 0
        limit = 100
        for _ in range(max_pages):
            page = await self.get_chats(unread_only=False, offset=offset, limit=limit)
            if not page:
                break
            all_chats.extend(page)
            offset += limit
        return all_chats

    async def get_all_items(self, max_pages: int = 20) -> List[Dict[str, Any]]:
        """Fetch all seller's listings via /core/v1/items (paginated).

        Returns raw item dicts: id, title, price, status, url, category, address.
        Used for cross-ad context in the LLM prompt.
        """
        all_items: List[Dict[str, Any]] = []
        page = 1
        per_page = 100
        for _ in range(max_pages):
            data = await self._request(
                "GET", "/core/v1/items",
                params={"page": page, "per_page": per_page},
            )
            resources = data.get("resources", []) if isinstance(data, dict) else []
            if not resources:
                break
            all_items.extend(resources)
            # Check if there are more pages
            meta = data.get("meta", {}) if isinstance(data, dict) else {}
            total = meta.get("total", 0) if isinstance(meta, dict) else 0
            if total and len(all_items) >= total:
                break
            if len(resources) < per_page:
                break
            page += 1
        return all_items

    async def get_messages(
        self,
        chat_id: str,
        limit: int = 100,
        offset: int = 0,
        sort: str = "asc",
    ) -> List[Message]:
        user_id = await self._ensure_user_id()
        params: Dict[str, Any] = {"offset": offset, "limit": limit, "sort": sort}
        data = await self._request(
            "GET",
            f"/messenger/v3/accounts/{user_id}/chats/{chat_id}/messages/",
            params=params,
        )
        # v3 returns array directly, not {"messages": [...]}
        raw_list = data if isinstance(data, list) else data.get("messages", [])
        messages: List[Message] = []
        for raw in raw_list:
            messages.append(self._parse_message(raw))
        return messages

    async def get_all_messages(self, chat_id: str, max_pages: int = 100) -> List[Message]:
        all_msgs: List[Message] = []
        offset = 0
        limit = 100
        for _ in range(max_pages):
            page = await self.get_messages(chat_id, limit=limit, offset=offset)
            if not page:
                break
            all_msgs.extend(page)
            offset += limit
        return all_msgs

    async def send_message(self, chat_id: str, text: str) -> bool:
        """Send a text message to a chat.

        Avito limits message length to ~1000 characters, so long messages
        are automatically split into multiple parts.
        """
        user_id = await self._ensure_user_id()
        # Avito message length limit is 1000 characters.
        MAX_LEN = 1000
        if len(text) <= MAX_LEN:
            await self._request(
                "POST",
                f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages",
                json={"type": "text", "message": {"text": text}},
            )
            return True
        # Split long text into chunks, trying to break on newlines.
        chunks: List[str] = []
        remaining = text
        while remaining:
            if len(remaining) <= MAX_LEN:
                chunks.append(remaining)
                break
            # Try to split on the last newline before MAX_LEN.
            cut = remaining.rfind("\n", 0, MAX_LEN)
            if cut == -1 or cut < MAX_LEN // 2:
                # No good newline — split on space, or hard cut.
                cut = remaining.rfind(" ", 0, MAX_LEN)
                if cut == -1 or cut < MAX_LEN // 2:
                    cut = MAX_LEN
            chunks.append(remaining[:cut].rstrip())
            remaining = remaining[cut:].lstrip()
        for chunk in chunks:
            if chunk:
                await self._request(
                    "POST",
                    f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages",
                    json={"type": "text", "message": {"text": chunk}},
                )
        return True

    async def read_chat(self, chat_id: str) -> bool:
        """Mark chat as read."""
        user_id = await self._ensure_user_id()
        await self._request(
            "POST",
            f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/read",
        )
        return True

    async def send_image(self, chat_id: str, image_id: str) -> bool:
        """Send a message with a previously uploaded image."""
        user_id = await self._ensure_user_id()
        await self._request(
            "POST",
            f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages/image",
            json={"image_id": image_id},
        )
        return True

    async def upload_image_bytes(self, content: bytes, filename: str = "photo.jpg") -> Optional[str]:
        """Upload raw image bytes to Avito and return the image_id.

        Uses ``POST /messenger/v1/accounts/{user_id}/uploadImages`` with
        multipart form-data (field ``uploadfile[]``). The API returns a JSON
        object whose single key is the image_id, e.g.::

            {"12345.abc": {"1280x960": "https://...", "140x105": "..."}}

        Returns the image_id string, or None on failure.
        """
        user_id = await self._ensure_user_id()
        url = f"{_AVITO_BASE}/messenger/v1/accounts/{user_id}/uploadImages"
        files = {"uploadfile[]": (filename, content, "image/jpeg")}
        # Multipart upload — must NOT send Content-Type: application/json,
        # httpx needs to set multipart/form-data with boundary automatically.
        upload_headers = {k: v for k, v in self._headers.items()
                          if k.lower() != "content-type"}
        last_exc: Optional[Exception] = None
        for attempt, delay in enumerate(_RETRY_BACKOFF, start=1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, headers=upload_headers, files=files)
                if resp.status_code == 401:
                    # Try token refresh once
                    if await self._try_refresh_token():
                        continue
                    raise AvitoAuthError("Invalid or expired token", 401, resp.text)
                if resp.status_code >= 400:
                    body = resp.text[:500]
                    print(f"[AVITO] upload_image error {resp.status_code}: {body}")
                    if resp.status_code in _RETRY_STATUS:
                        last_exc = AvitoApiError(f"upload {resp.status_code}", resp.status_code, resp.text)
                        await asyncio.sleep(delay)
                        continue
                    return None
                data = resp.json()
                # The response is {image_id: {sizes...}} — return the first key
                if isinstance(data, dict) and data:
                    return next(iter(data.keys()))
                print(f"[AVITO] upload_image unexpected response: {data}")
                return None
            except (httpx.NetworkError, httpx.TimeoutException) as exc:
                last_exc = exc
                print(f"[AVITO] upload_image attempt {attempt} failed ({exc}), retrying in {delay}s...")
                await asyncio.sleep(delay)
        if last_exc:
            print(f"[AVITO] upload_image exhausted retries: {last_exc}")
        return None

    @staticmethod
    def _ensure_jpeg(content: bytes) -> bytes:
        """Convert image bytes to JPEG if not already JPEG/PNG.

        Avito only accepts JPEG, PNG, HEIC, GIF, BMP. Many CDNs (Ozon, etc.)
        serve WEBP/AVIF even when the URL ends in .jpg. This detects the
        actual format from magic bytes and converts to JPEG via Pillow when
        needed.
        """
        # JPEG: FF D8 | PNG: 89 50 4E 47 | GIF: 47 49 46 | BMP: 42 4D
        # HEIF/HEIC: 00 00 00 ?? 66 74 79 70 68 65 69 63
        if content[:2] == b"\xff\xd8":
            return content  # already JPEG
        if content[:4] == b"\x89PNG":
            return content  # PNG — Avito accepts it
        if content[:3] == b"GIF":
            return content  # GIF — Avito accepts it
        if content[:2] == b"BM":
            return content  # BMP — Avito accepts it
        # WEBP: RIFF....WEBP | AVIF: RIFF....AVI F → convert to JPEG
        try:
            from io import BytesIO
            from PIL import Image
            img = Image.open(BytesIO(content))
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGB")
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=92)
            return buf.getvalue()
        except Exception as exc:
            print(f"[AVITO] image conversion to JPEG failed: {exc}")
            return content  # let Avito try the original

    @staticmethod
    def _cache_path_for_url(image_url: str) -> Path:
        """Return the local cache file path for a given image URL."""
        url_hash = hashlib.sha1(image_url.encode()).hexdigest()[:16]
        return _PHOTO_CACHE_DIR / f"{url_hash}.jpg"

    async def upload_image_from_url(self, image_url: str) -> Optional[str]:
        """Download an image from ``image_url`` and upload it to Avito.

        Automatically converts WEBP/AVIF to JPEG (Avito doesn't accept WEBP).
        Uses a local disk cache to avoid re-downloading/converting the same
        photo on repeated sends. Returns the image_id, or None on failure.
        """
        cache_path = self._cache_path_for_url(image_url)

        # 1. Try cache first — skip download + conversion entirely
        if cache_path.exists():
            content = cache_path.read_bytes()
            print(f"[AVITO] photo cache hit: {image_url} → {cache_path.name}")
        else:
            # 2. Download
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=60.0)) as client:
                    resp = await client.get(image_url, follow_redirects=True)
                if resp.status_code != 200:
                    print(f"[AVITO] download image {image_url} failed: {resp.status_code}")
                    return None
                raw = resp.content
            except Exception as exc:
                print(f"[AVITO] download image {image_url} error: {exc}")
                return None
            # 3. Convert WEBP/AVIF → JPEG
            content = self._ensure_jpeg(raw)
            # 4. Save to cache for next time
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_bytes(content)
            except Exception as exc:
                print(f"[AVITO] photo cache write failed: {exc}")
        # 5. Upload to Avito
        return await self.upload_image_bytes(content, "photo.jpg")

    async def send_photo_from_url(self, chat_id: str, image_url: str) -> bool:
        """Download image from URL, upload to Avito, send as real image in chat.

        This is the high-level convenience method: given a public photo URL,
        the bot downloads it, uploads to Avito's image storage, and sends it
        as an actual image message (not a text link).

        Returns True on success, False on any failure.
        """
        image_id = await self.upload_image_from_url(image_url)
        if not image_id:
            print(f"[AVITO] send_photo_from_url: upload failed for {image_url}")
            return False
        try:
            await self.send_image(chat_id, image_id)
            return True
        except Exception as exc:
            print(f"[AVITO] send_photo_from_url: send failed for {image_url}: {exc}")
            return False

    async def get_chat(self, chat_id: str) -> Dict[str, Any]:
        user_id = await self._ensure_user_id()
        return await self._request(
            "GET",
            f"/messenger/v1/accounts/{user_id}/chats/{chat_id}",
        ) or {}

    async def get_item_info(self, item_id: int) -> Dict[str, Any]:
        """Fetch item info, merging data from two Avito endpoints.

        - /core/v1/accounts/{user_id}/items/{id} returns status/url/time/vas
          but NOT title/price/description.
        - /core/v1/items (list) returns title/price/category/address but NOT
          description or status.

        We merge both so callers get as much data as possible. Description is
        not exposed by any Avito API endpoint we have access to.
        """
        user_id = await self._ensure_user_id()
        # 1. Single-item endpoint: status, url, timestamps
        base: Dict[str, Any] = {}
        try:
            data = await self._request("GET", f"/core/v1/accounts/{user_id}/items/{item_id}")
            if isinstance(data, dict):
                base = data
        except Exception as exc:
            print(f"[AVITO] get_item_info single-item error: {exc}")

        # 2. List endpoint: title, price, category, address
        try:
            listing = await self._request("GET", "/core/v1/items", params={"per_page": 100})
            resources = listing.get("resources", []) if isinstance(listing, dict) else []
            for item in resources:
                if item.get("id") == item_id:
                    base.update({
                        k: v for k, v in item.items()
                        if k not in base or not base.get(k)
                    })
                    break
        except Exception as exc:
            print(f"[AVITO] get_item_info list endpoint error: {exc}")

        return base

    @staticmethod
    def _parse_chat(raw: Dict[str, Any]) -> Chat:
        context = raw.get("context", {}) or {}
        context_type = context.get("type", "")
        context_value = context.get("value", {}) or {}
        last = raw.get("last_message", {}) or {}
        last_content = last.get("content", {}) or {}
        return Chat(
            id=str(raw.get("id", "")),
            context_type=context_type,
            context_id=context_value.get("id", 0),
            title=context_value.get("title", ""),
            unread_counter=raw.get("unread_counter", 0),
            last_message_text=last_content.get("text", ""),
            updated=raw.get("updated", ""),
            users=raw.get("users", []),
            item_url=context_value.get("url", ""),
            price_string=context_value.get("price_string", ""),
        )

    @staticmethod
    def _parse_message(raw: Dict[str, Any]) -> Message:
        content = raw.get("content", {})
        text = content.get("text", "") if isinstance(content, dict) else ""
        return Message(
            id=str(raw.get("id", "")),
            author_id=raw.get("author_id", 0),
            created=raw.get("created", 0),
            text=text,
            direction=raw.get("direction", ""),
            message_type=raw.get("type", ""),
        )
