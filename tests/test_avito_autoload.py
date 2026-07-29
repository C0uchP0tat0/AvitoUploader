"""Tests for Autoload profile body builder (no live API calls)."""
from __future__ import annotations

import pytest

from app.avito_autoload import build_profile_body


def test_build_profile_body_ok():
    body = build_profile_body(
        feed_url="https://cdn.example.com/feed.xml",
        feed_name="test_feed",
        report_email="seller@example.com",
    )
    assert body["autoload_enabled"] is True
    assert body["agreement"] is True
    assert body["report_email"] == "seller@example.com"
    assert body["schedule"] == []
    assert body["feeds_data"] == [
        {"feed_name": "test_feed", "feed_url": "https://cdn.example.com/feed.xml"}
    ]


def test_build_profile_body_rejects_bad_url():
    with pytest.raises(ValueError, match="feed_url"):
        build_profile_body(
            feed_url="ftp://x",
            report_email="a@b.c",
        )


def test_build_profile_body_rejects_bad_email():
    with pytest.raises(ValueError, match="report_email"):
        build_profile_body(
            feed_url="https://x/y.xml",
            report_email="",
        )
