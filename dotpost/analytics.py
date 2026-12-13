"""Daily numbers for every post and account, kept forever, plus the weekly report.

- Posts younger than 90 days get a snapshot every day; older posts once a week
  (Mondays), so history keeps growing without wasting API quota.
- X charges for reads, so X posts are only read while the monthly spend limit
  has room, and each read is added to the spend.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Callable

from . import activity
from .adapters import AdapterError, NotSupported, build_adapter
from .adapters.x import COST_READ
from .crypto import TokenCipher
from .store import Store, parse_dt, utcnow

DAILY_WINDOW = timedelta(days=90)


def pull_stats(store: Store, cipher: TokenCipher, *, today: date | None = None, now: datetime | None = None,
               adapter_factory: Callable = build_adapter) -> dict[str, int]:
    now = now or utcnow()
    today = today or now.date()
    settings = store.get_settings()
    spent = float(settings.get("x_spend_month_usd") or 0)
    limit = float(settings.get("x_monthly_limit_usd") or 0)
    accounts = {a["id"]: a for a in store.list_accounts()}
    adapters: dict[str, Any] = {}

    def adapter_for(account_id: str):
        if account_id not in adapters:
            a = accounts[account_id]
            adapters[account_id] = adapter_factory(a["platform"], cipher.decrypt(a["credentials_encrypted"]))
        return adapters[account_id]

    counts = {"posts": 0, "accounts": 0, "skipped": 0, "errors": 0}
    rows = []
    for t in store.select("post_targets", {"status": "eq.posted"}):
        account = accounts.get(t["account_id"])
        posted = parse_dt(t.get("posted_at") or t.get("scheduled_at"))
        if not account or not t.get("platform_post_id") or not posted:
            continue
        if now - posted > DAILY_WINDOW and today.weekday() != 0:
            continue
        if account["platform"] == "x":
            if spent + COST_READ > limit:
                counts["skipped"] += 1
                continue
            spent += COST_READ
        try:
            s = adapter_for(account["id"]).get_stats(t["platform_post_id"])
        except NotSupported:
            counts["skipped"] += 1
            continue
        except AdapterError:
            counts["errors"] += 1
            continue
        rows.append({"target_id": t["id"], "captured_on": today.isoformat(), "views": s.views,
                     "likes": s.likes, "comments": s.comments, "shares": s.shares, "saves": s.saves,
                     "extra": s.extra or {}})
        counts["posts"] += 1
    if rows:
        store.upsert("post_stats", rows, "target_id,captured_on")
    acc_rows = []
    for a in accounts.values():
        if a["platform"] == "x" or not a.get("enabled", True):
            continue  # X account reads cost money and add little
        try:
            s = adapter_for(a["id"]).get_account_stats()
        except (NotSupported, AdapterError):
            continue
        acc_rows.append({"account_id": a["id"], "captured_on": today.isoformat(),
                         "followers": s.followers, "reach": s.reach, "extra": s.extra or {}})
        counts["accounts"] += 1
    if acc_rows:
        store.upsert("account_stats", acc_rows, "account_id,captured_on")
    if spent != float(settings.get("x_spend_month_usd") or 0):
        store.update_settings({"x_spend_month_usd": round(spent, 4)})
    for aid, ad in adapters.items():
        if ad.credentials_changed:
            store.update_account(aid, {"credentials_encrypted": cipher.encrypt(ad.credentials)})
    activity.log(store, "builtin_agent", "pulled_stats", detail=None, **counts)
    return counts


def _latest_in(stats: list[dict[str, Any]], end: date) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for s in sorted(stats, key=lambda s: str(s["captured_on"])):
        if str(s["captured_on"]) <= end.isoformat():
            out[s["target_id"]] = s
    return out


def post_stats(store: Store, target_id: str) -> list[dict[str, Any]]:
    return store.select("post_stats", {"target_id": f"eq.{target_id}"}, order="captured_on.asc")


def account_stats(store: Store, account_id: str) -> list[dict[str, Any]]:
    return store.select("account_stats", {"account_id": f"eq.{account_id}"}, order="captured_on.asc")


def report(store: Store, start: date, end: date) -> dict[str, Any]:
    """Totals per platform for posts published between start and end (inclusive)."""
    accounts = {a["id"]: a for a in store.list_accounts()}
    targets = [t for t in store.select("post_targets", {"status": "eq.posted"})
               if parse_dt(t.get("posted_at")) and start <= parse_dt(t["posted_at"]).date() <= end]
    stats = store.select("post_stats", {"captured_on": f"lte.{end.isoformat()}"})
    latest = _latest_in(stats, end)
    per: dict[str, dict[str, Any]] = defaultdict(lambda: {"posts": 0, "views": 0, "likes": 0, "comments": 0,
                                                          "shares": 0, "saves": 0})
    top = []
    for t in targets:
        platform = accounts.get(t["account_id"], {}).get("platform", "?")
        s = latest.get(t["id"], {})
        p = per[platform]
        p["posts"] += 1
        for k in ("views", "likes", "comments", "shares", "saves"):
            p[k] += int(s.get(k) or 0)
        top.append({"target_id": t["id"], "platform": platform, "url": t.get("platform_url"),
                    "views": int(s.get("views") or 0), "likes": int(s.get("likes") or 0)})
    followers = {}
    for aid, a in accounts.items():
        rows = [r for r in account_stats(store, aid) if r.get("followers") is not None]
        before = [r for r in rows if str(r["captured_on"]) < start.isoformat()]
        upto = [r for r in rows if str(r["captured_on"]) <= end.isoformat()]
        if upto:
            base = (before[-1] if before else upto[0])["followers"]
            followers[a.get("handle") or aid] = {"platform": a["platform"], "now": upto[-1]["followers"],
                                                 "change": upto[-1]["followers"] - base}
    clicks = [c for c in store.select("link_clicks", {"clicked_at": f"gte.{start.isoformat()}"})
              if str(c.get("clicked_at"))[:10] <= end.isoformat()]
    settings = store.get_settings()
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "platforms": dict(per),
        "top_posts": sorted(top, key=lambda r: -r["views"])[:5],
        "followers": followers,
        "link_clicks": len(clicks),
        "x_spend_month_usd": float(settings.get("x_spend_month_usd") or 0),
    }
