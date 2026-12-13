"""Posting times: best times learnt from SacD's own numbers, with a fallback.

settings.best_times looks like
  {"youtube": [{"dow": 4, "hour": 19, "minute": 30, "score": 1.4, "posts": 6}], ...}
with Monday = 0. Until a platform has enough history, the fallback time
(19:30 in Asia/Kolkata by default) is used every day.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from statistics import mean
from typing import Any
from zoneinfo import ZoneInfo

from .store import Store, parse_dt, utcnow

MIN_POSTS = 6  # posts a platform needs before its own best times are used
MIN_SLOT_POSTS = 2
GAP = timedelta(minutes=90)  # keep posts on one platform this far apart
LEAD = timedelta(minutes=15)  # never suggest a time sooner than this


def _tz(settings: dict[str, Any]) -> ZoneInfo:
    return ZoneInfo(settings.get("timezone") or "Asia/Kolkata")


def _fallback(settings: dict[str, Any]) -> time:
    raw = str(settings.get("fallback_time") or "19:30")
    hh, mm = raw.split(":")[:2]
    return time(int(hh), int(mm))


def suggest_times(settings: dict[str, Any], platform: str, *, count: int = 3,
                  now: datetime | None = None, taken: list[datetime] | None = None,
                  days: int = 14) -> list[dict[str, Any]]:
    now = now or utcnow()
    tz = _tz(settings)
    taken = taken or []
    slots = (settings.get("best_times") or {}).get(platform) or []
    local_now = now.astimezone(tz)
    candidates: list[tuple[float, datetime, str]] = []
    for d in range(days + 1):
        day = (local_now + timedelta(days=d)).date()
        if slots:
            for s in slots:
                if day.weekday() == int(s["dow"]):
                    when = datetime.combine(day, time(int(s["hour"]), int(s.get("minute", 0))), tz)
                    candidates.append((float(s.get("score", 1)), when, "best time from your numbers"))
        else:
            when = datetime.combine(day, _fallback(settings), tz)
            candidates.append((1.0, when, "default time (not enough history yet)"))
    out = []
    for score, when, why in sorted(candidates, key=lambda c: (c[1])):
        if when < now + LEAD:
            continue
        if any(abs(when - t) < GAP for t in taken):
            continue
        out.append({"at": when.isoformat(), "score": round(score, 2), "why": why})
    # best score first within the first couple of weeks, then soonest
    out.sort(key=lambda c: (-c["score"], c["at"]))
    return out[:count]


def taken_times(store: Store, platform: str, now: datetime) -> list[datetime]:
    accounts = {a["id"] for a in store.list_accounts() if a["platform"] == platform}
    rows = store.select("post_targets", {"status": "in.(draft,scheduled,platform_scheduled,held)",
                                         "scheduled_at": f"gte.{now.isoformat()}"})
    return [parse_dt(r["scheduled_at"]) for r in rows if r["account_id"] in accounts]


def compute_best_times(store: Store) -> dict[str, list[dict[str, Any]]]:
    """Score each weekday-hour by how SacD's posts there did against the platform average."""
    settings = store.get_settings()
    tz = _tz(settings)
    accounts = {a["id"]: a["platform"] for a in store.list_accounts()}
    targets = store.select("post_targets", {"status": "eq.posted"})
    latest: dict[str, dict[str, Any]] = {}
    for s in store.select("post_stats", order="captured_on.asc"):
        latest[s["target_id"]] = s  # last snapshot wins
    per_platform: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for t in targets:
        stat = latest.get(t["id"])
        when = parse_dt(t.get("posted_at") or t.get("scheduled_at"))
        if not stat or not when:
            continue
        value = stat.get("views")
        if value is None:
            value = (stat.get("likes") or 0) + 2 * (stat.get("comments") or 0) + 3 * (stat.get("shares") or 0)
        per_platform[accounts.get(t["account_id"], "?")].append((when.astimezone(tz), float(value)))
    result: dict[str, list[dict[str, Any]]] = {}
    for platform, rows in per_platform.items():
        if len(rows) < MIN_POSTS:
            continue
        avg = mean(v for _, v in rows) or 1.0
        buckets: dict[tuple[int, int], list[tuple[datetime, float]]] = defaultdict(list)
        for when, v in rows:
            buckets[(when.weekday(), when.hour)].append((when, v))
        scored = []
        for (dow, hour), items in buckets.items():
            if len(items) < MIN_SLOT_POSTS:
                continue
            minute = 30 if mean(w.minute for w, _ in items) >= 15 else 0
            scored.append({"dow": dow, "hour": hour, "minute": minute,
                           "score": round(mean(v for _, v in items) / avg, 2), "posts": len(items)})
        scored = [s for s in sorted(scored, key=lambda s: -s["score"]) if s["score"] >= 1.0][:7]
        if scored:
            result[platform] = scored
    store.update_settings({"best_times": result})
    return result
