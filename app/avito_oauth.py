"""Avito OAuth2 token manager.

Flow:
1. User opens authorization URL in browser, gets code.
2. exchange_code(code, client_id, client_secret) → access_token + refresh_token.
3. On expiry / 401: refresh_access_token(refresh_token, client_id, client_secret) → new tokens.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

_AVITO_TOKEN_URL = "https://api.avito.ru/token"


class AvitoOAuthError(Exception):
    pass


def build_authorize_url(client_id: str, redirect_uri: str = "https://localhost", state: str = "bot") -> str:
    """Return the URL the user must visit to grant access."""
    return (
        f"https://www.avito.ru/oauth"
        f"?client_id={client_id}"
        f"&redirect_uri={redirect_uri}"
        f"&response_type=code"
        f"&state={state}"
    )


def exchange_code(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str = "https://localhost",
) -> dict[str, Any]:
    """Exchange authorization code for tokens.

    Returns dict with at least:
      access_token, refresh_token, token_type, expires_in
    """
    resp = httpx.post(
        _AVITO_TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        },
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise AvitoOAuthError(f"Token exchange failed {resp.status_code}: {resp.text}")
    data = resp.json()
    if "access_token" not in data:
        raise AvitoOAuthError(f"Invalid token response: {data}")
    data["_obtained_at"] = time.time()
    return data


def get_client_credentials_token(
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    """Get a token for your own account without browser authorization.

    Uses grant_type=client_credentials — requires only client_id and
    client_secret. Suitable for bots that access the app owner's own
    Avito account. No refresh_token is returned; call this again to
    obtain a fresh token after expiry.

    Returns dict with at least:
      access_token, token_type, expires_in
    """
    resp = httpx.post(
        _AVITO_TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise AvitoOAuthError(f"Client credentials auth failed {resp.status_code}: {resp.text}")
    data = resp.json()
    if "access_token" not in data:
        raise AvitoOAuthError(f"Invalid token response: {data}")
    data["_obtained_at"] = time.time()
    return data


def refresh_access_token(
    refresh_token: str,
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    """Refresh tokens using refresh_token.

    Returns dict with at least:
      access_token, refresh_token, token_type, expires_in
    """
    resp = httpx.post(
        _AVITO_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise AvitoOAuthError(f"Token refresh failed {resp.status_code}: {resp.text}")
    data = resp.json()
    if "access_token" not in data:
        raise AvitoOAuthError(f"Invalid refresh response: {data}")
    data["_obtained_at"] = time.time()
    return data


def is_token_expired(token_data: dict[str, Any], buffer_seconds: int = 300) -> bool:
    """Return True if the token expires within buffer_seconds (default 5 min)."""
    obtained = token_data.get("_obtained_at", 0)
    expires_in = token_data.get("expires_in", 3600)
    return time.time() > obtained + expires_in - buffer_seconds
