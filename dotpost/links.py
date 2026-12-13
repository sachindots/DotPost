"""DotPost short links. The redirect page (web/public/l/) calls open_short_link in Supabase."""

from __future__ import annotations

import secrets
import string
from typing import Any
from urllib.parse import urlparse

from .store import Store

ALPHABET = string.ascii_letters + string.digits


def new_code(n: int = 6) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def create_short_link(store: Store, url: str, link_base: str, post_id: str | None = None) -> dict[str, Any]:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("only http and https links can be shortened")
    existing = store.select("short_links", {"target_url": f"eq.{url}"}, limit=1)
    row = existing[0] if existing else None
    if not row:
        for _ in range(5):
            code = new_code()
            if not store.select("short_links", {"code": f"eq.{code}"}):
                row = store.insert("short_links", {"code": code, "target_url": url, "post_id": post_id})[0]
                break
        else:  # pragma: no cover - 62^6 codes
            raise RuntimeError("could not find a free short code")
    return {**row, "short_url": f"{link_base}{row['code']}" if link_base else None}


def link_clicks(store: Store, code: str) -> dict[str, Any]:
    rows = store.select("short_links", {"code": f"eq.{code}"})
    if not rows:
        raise KeyError(code)
    clicks = store.select("link_clicks", {"code": f"eq.{code}"}, order="clicked_at.desc", limit=500)
    by_day: dict[str, int] = {}
    for c in clicks:
        day = str(c.get("clicked_at") or c.get("created_at"))[:10]
        by_day[day] = by_day.get(day, 0) + 1
    return {**rows[0], "by_day": by_day}
