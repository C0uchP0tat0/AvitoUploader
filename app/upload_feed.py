"""Set Autoload feed URL in Avito profile and trigger upload.

Flow:
  1) POST /autoload/v2/profile  — write feeds_data[{feed_name, feed_url}]
  2) POST /autoload/v1/upload   — Avito downloads the XML from that URL (≤1/hour)

Usage:
  pipenv run python -m app.upload_feed --feed-url https://example.com/avito_feed.xml
  pipenv run python -m app.upload_feed --feed-url ... --profile-only
  pipenv run python -m app.upload_feed --upload-only
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from app.avito_autoload import (
    AvitoAutoloadClient,
    AvitoAutoloadError,
    build_profile_body,
)


def _load_env() -> None:
    load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")


def _client() -> AvitoAutoloadClient:
    client_id = os.getenv("AVITO_CLIENT_ID", "").strip()
    client_secret = os.getenv("AVITO_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise SystemExit("AVITO_CLIENT_ID / AVITO_CLIENT_SECRET missing in .env")
    return AvitoAutoloadClient.from_client_credentials(client_id, client_secret)


def main(argv: list[str] | None = None) -> int:
    _load_env()
    parser = argparse.ArgumentParser(
        description="Configure Avito Autoload feed URL and start upload"
    )
    parser.add_argument(
        "--feed-url",
        default=os.getenv("AVITO_FEED_URL", ""),
        help="Public HTTPS URL of the XML feed (or set AVITO_FEED_URL)",
    )
    parser.add_argument(
        "--feed-name",
        default=os.getenv("AVITO_FEED_NAME", "turistore_feed"),
        help="Feed label in Avito reports",
    )
    parser.add_argument(
        "--email",
        default=os.getenv("AVITO_REPORT_EMAIL", ""),
        help="Email for autoload reports (or AVITO_REPORT_EMAIL)",
    )
    parser.add_argument(
        "--profile-only",
        action="store_true",
        help="Only update profile (do not call /upload)",
    )
    parser.add_argument(
        "--upload-only",
        action="store_true",
        help="Only trigger /upload using URL already saved in profile",
    )
    parser.add_argument(
        "--wait",
        type=int,
        default=0,
        metavar="SEC",
        help="After upload, wait N seconds and print last completed report",
    )
    parser.add_argument(
        "--show-profile",
        action="store_true",
        help="Print current profile and exit",
    )
    args = parser.parse_args(argv)

    try:
        client = _client()
    except Exception as exc:
        print(f"Auth failed: {exc}", file=sys.stderr)
        return 1

    if args.show_profile:
        try:
            profile = client.get_profile_v2()
        except AvitoAutoloadError as exc:
            print(f"get_profile failed: {exc}", file=sys.stderr)
            print(exc.response_body[:1000], file=sys.stderr)
            return 1
        print(json.dumps(profile, ensure_ascii=False, indent=2))
        return 0

    if not args.upload_only:
        if not args.feed_url:
            print("Need --feed-url or AVITO_FEED_URL", file=sys.stderr)
            return 1
        if not args.email:
            print("Need --email or AVITO_REPORT_EMAIL", file=sys.stderr)
            return 1
        try:
            body = build_profile_body(
                feed_url=args.feed_url,
                feed_name=args.feed_name,
                report_email=args.email,
            )
        except ValueError as exc:
            print(f"Invalid args: {exc}", file=sys.stderr)
            return 1

        print("Updating Autoload profile…")
        print(json.dumps(body, ensure_ascii=False, indent=2))
        try:
            result = client.create_or_update_profile_v2(body)
        except AvitoAutoloadError as exc:
            print(f"profile update failed: {exc}", file=sys.stderr)
            print(exc.response_body[:1500], file=sys.stderr)
            if exc.status_code == 403:
                print(
                    "\nAPI не даёт менять профиль автозагрузки для этого приложения.\n"
                    "Сделайте вручную:\n"
                    "  1) Откройте https://www.avito.ru/autoload/settings\n"
                    f"  2) Вставьте ссылку на фид: {args.feed_url}\n"
                    f"  3) Укажите email отчётов: {args.email}\n"
                    "  4) Сохраните, затем запустите:\n"
                    "     pipenv run python -m app.upload_feed --upload-only\n",
                    file=sys.stderr,
                )
            return 1
        print("Profile OK:", json.dumps(result, ensure_ascii=False) if result else "(empty 200)")

        # verify
        try:
            profile = client.get_profile_v2()
            print("Current profile feeds_data:", json.dumps(profile.get("feeds_data"), ensure_ascii=False))
        except AvitoAutoloadError as exc:
            print(f"warn: could not re-read profile: {exc}", file=sys.stderr)

    if args.profile_only:
        return 0

    print("Starting Autoload upload (POST /autoload/v1/upload)…")
    try:
        upload_result = client.upload()
    except AvitoAutoloadError as exc:
        print(f"upload failed: {exc}", file=sys.stderr)
        print(exc.response_body[:1500], file=sys.stderr)
        return 1
    print("Upload started:", json.dumps(upload_result, ensure_ascii=False) if upload_result else "OK (200)")

    if args.wait > 0:
        print(f"Waiting {args.wait}s for report…")
        time.sleep(args.wait)
        try:
            report = client.get_last_completed_report_v3()
            print("Last completed report:")
            print(json.dumps(report, ensure_ascii=False, indent=2)[:4000])
        except AvitoAutoloadError as exc:
            print(f"report fetch failed: {exc}", file=sys.stderr)
            print(exc.response_body[:1000], file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
