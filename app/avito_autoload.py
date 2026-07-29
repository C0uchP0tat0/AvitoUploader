"""Avito Autoload API helpers (category docs, profile, upload)."""
from __future__ import annotations

from typing import Any, Optional

import httpx

from app.avito_oauth import get_client_credentials_token

_AVITO_BASE = "https://api.avito.ru"


class AvitoAutoloadError(Exception):
    def __init__(self, message: str, status_code: int = 0, response_body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class AvitoAutoloadClient:
    def __init__(self, token: str, timeout: float = 60.0) -> None:
        self._token = token
        self._timeout = httpx.Timeout(timeout)
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    @classmethod
    def from_client_credentials(
        cls,
        client_id: str,
        client_secret: str,
        timeout: float = 60.0,
    ) -> "AvitoAutoloadClient":
        data = get_client_credentials_token(client_id, client_secret)
        return cls(token=data["access_token"], timeout=timeout)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"{_AVITO_BASE}{path}"
        headers = dict(self._headers)
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)
        with httpx.Client(timeout=self._timeout, headers=headers) as client:
            resp = client.request(method, url, **kwargs)
        if resp.status_code == 304:
            return None
        if resp.status_code >= 400:
            raise AvitoAutoloadError(
                f"Autoload API {resp.status_code}: {resp.text[:500]}",
                resp.status_code,
                resp.text,
            )
        if resp.status_code == 204 or not resp.content:
            return None
        try:
            return resp.json()
        except Exception:
            return {"_raw": resp.text, "_status": resp.status_code}

    def get_user_docs_tree(self, if_modified_since: Optional[str] = None) -> Any:
        """GET /autoload/v1/user-docs/tree — full Avito category tree."""
        headers = {}
        if if_modified_since:
            headers["If-Modified-Since"] = if_modified_since
        return self._request("GET", "/autoload/v1/user-docs/tree", headers=headers)

    def get_user_docs_node_fields(self, node_slug: str) -> Any:
        """GET /autoload/v1/user-docs/node/{slug}/fields — required XML fields."""
        return self._request("GET", f"/autoload/v1/user-docs/node/{node_slug}/fields")

    def get_profile_v2(self) -> Any:
        """GET /autoload/v2/profile."""
        return self._request("GET", "/autoload/v2/profile")

    def create_or_update_profile_v2(self, body: dict[str, Any]) -> Any:
        """POST /autoload/v2/profile — set feeds_data / schedule / email."""
        return self._request("POST", "/autoload/v2/profile", json=body)

    def upload(self) -> Any:
        """POST /autoload/v1/upload — start immediate feed download (max 1/hour)."""
        return self._request("POST", "/autoload/v1/upload")

    def get_last_completed_report_v3(self) -> Any:
        """GET /autoload/v3/reports/last_completed_report."""
        return self._request("GET", "/autoload/v3/reports/last_completed_report")

    def get_reports_v2(self, page: int = 1, per_page: int = 10) -> Any:
        return self._request(
            "GET",
            "/autoload/v2/reports",
            params={"page": page, "per_page": per_page},
        )


def build_profile_body(
    *,
    feed_url: str,
    feed_name: str = "turistore_feed",
    report_email: str,
    autoload_enabled: bool = True,
    schedule: Optional[list[dict[str, Any]]] = None,
    agreement: bool = True,
) -> dict[str, Any]:
    """Build UpsertProfileInV2 payload."""
    if not feed_url.startswith(("http://", "https://")):
        raise ValueError("feed_url must start with http:// or https://")
    if not report_email or "@" not in report_email:
        raise ValueError("report_email is required")
    return {
        "agreement": agreement,
        "autoload_enabled": autoload_enabled,
        "report_email": report_email,
        "schedule": schedule if schedule is not None else [],
        "feeds_data": [
            {
                "feed_name": feed_name,
                "feed_url": feed_url,
            }
        ],
    }
