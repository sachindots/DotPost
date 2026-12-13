"""Comments inbox, approved replies, and repost suggestions.

Nothing here talks to the public without SacD's yes: replies go out only when a
comment's reply_status is "approved", and reposts only when a suggestion is
"approved" (both set by decide() in approvals.py).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from . import activity
from .adapters import AdapterError, NotSupported, build_adapter
from .approvals import request_approval
from .crypto import TokenCipher
from .notify import Notifier
from .scheduling import suggest_times, taken_times
from .store import Store, parse_dt, utcnow

COMMENT_WINDOW = timedelta(days=14)
REPOST_MIN_AGE = timedelta(days=30)


def _adapters(store: Store, cipher: TokenCipher, factory: Callable):
    accounts = {a["id"]: a for a in store.list_accounts()}
    cache: dict[str, Any] = {}

    def get(account_id: str):
        if account_id not in cache:
            a = accounts[account_id]
            cache[account_id] = factory(a["platform"], cipher.decrypt(a["credentials_encrypted"]))
        return cache[account_id]

    def save():
        for aid, ad in cache.items():
            if ad.credentials_changed:
                store.update_account(aid, {"credentials_encrypted": cipher.encrypt(ad.credentials)})

    return accounts, get, save


def sync_comments(store: Store, cipher: TokenCipher, *, now: datetime | None = None,
                  adapter_factory: Callable = build_adapter) -> int:
    """Fetch new comments on recent posts (YouTube and Instagram; X reads cost money)."""
    now = now or utcnow()
    accounts, get, save = _adapters(store, cipher, adapter_factory)
    added = 0
    for t in store.select("post_targets", {"status": "eq.posted"}):
        a = accounts.get(t["account_id"])
        posted = parse_dt(t.get("posted_at"))
        if not a or a["platform"] not in ("youtube", "instagram") or not posted or now - posted > COMMENT_WINDOW:
            continue
        try:
            items = get(a["id"]).list_comments(t["platform_post_id"])
        except (NotSupported, AdapterError):
            continue
        known = {c["platform_comment_id"] for c in store.select("comments", {"target_id": f"eq.{t['id']}"})}
        new = [{"target_id": t["id"], "account_id": a["id"], "platform_comment_id": c.platform_comment_id,
                "author": c.author, "body": c.body, "commented_at": c.commented_at,
                "reply_status": "none"}
               for c in items if c.platform_comment_id not in known and not c.is_own]
        if new:
            store.insert("comments", new)
            added += len(new)
    save()
    return added


def send_approved_replies(store: Store, cipher: TokenCipher, notifier: Notifier, *,
                          adapter_factory: Callable = build_adapter) -> int:
    accounts, get, save = _adapters(store, cipher, adapter_factory)
    sent = 0
    for c in store.select("comments", {"reply_status": "eq.approved", "sent_at": "is.null"}):
        targets = store.select("post_targets", {"id": f"eq.{c['target_id']}"})
        if not targets or not c.get("reply_draft"):
            continue
        t = targets[0]
        try:
            reply_id = get(t["account_id"]).reply_comment(t["platform_post_id"], c["platform_comment_id"],
                                                          c["reply_draft"])
        except AdapterError as exc:
            notifier.send(f"DotPost: your approved reply to {c.get('author') or 'a comment'} didn't go out.\n"
                          f"{str(exc)[:300]}")
            store.patch("comments", {"id": f"eq.{c['id']}"}, {"reply_status": "drafted"})
            continue
        store.patch("comments", {"id": f"eq.{c['id']}"},
                    {"reply_status": "sent", "reply_platform_id": reply_id, "sent_at": utcnow()})
        activity.log(store, "owner", "reply_sent", "comment", c["id"])
        sent += 1
    save()
    return sent


def suggest_reposts(store: Store, notifier: Notifier, *, now: datetime | None = None, limit: int = 3) -> list[dict]:
    """Pick old posts that did best and ask SacD whether to post them again."""
    now = now or utcnow()
    already = {r["source_target_id"] for r in store.select("reposts")}
    latest: dict[str, dict[str, Any]] = {}
    for s in store.select("post_stats", order="captured_on.asc"):
        latest[s["target_id"]] = s
    accounts = {a["id"]: a for a in store.list_accounts()}
    by_platform: dict[str, list[tuple[float, dict]]] = {}
    for t in store.select("post_targets", {"status": "eq.posted"}):
        posted = parse_dt(t.get("posted_at"))
        if t["id"] in already or not posted or now - posted < REPOST_MIN_AGE or t["id"] not in latest:
            continue
        s = latest[t["id"]]
        score = float(s.get("views") or 0) + 5 * float(s.get("likes") or 0)
        platform = accounts.get(t["account_id"], {}).get("platform", "?")
        by_platform.setdefault(platform, []).append((score, t))
    picks = []
    for platform, items in by_platform.items():
        items.sort(key=lambda x: -x[0])
        avg = sum(i[0] for i in items) / len(items)
        for score, t in items[:1]:
            if score <= avg * 1.2 and len(items) > 1:
                continue
            picks.append((score, platform, t))
    picks.sort(key=lambda p: -p[0])
    out = []
    for score, platform, t in picks[:limit]:
        post = store.get_post(t["post_id"]) or {}
        text = (t.get("text_override") or post.get("base_text") or "")[:300]
        reason = f"One of your best {platform} posts (score {int(score)}), first posted {str(t['posted_at'])[:10]}."
        row = store.insert("reposts", {"source_target_id": t["id"], "reason": reason, "status": "suggested"})[0]
        request_approval(store, notifier, "repost", row["id"],
                         f"Post this again on {platform}?\n{reason}\n\n{text}")
        out.append(row)
    return out


def schedule_approved_reposts(store: Store, *, now: datetime | None = None) -> int:
    """Turn approved repost suggestions into new scheduled posts at the next good time."""
    now = now or utcnow()
    settings = store.get_settings()
    made = 0
    for r in store.select("reposts", {"status": "eq.approved"}):
        src = store.select("post_targets", {"id": f"eq.{r['source_target_id']}"})
        if not src:
            store.patch("reposts", {"id": f"eq.{r['id']}"}, {"status": "rejected"})
            continue
        t = src[0]
        post = store.get_post(t["post_id"]) or {}
        account = store.get_account(t["account_id"]) or {}
        slot = suggest_times(settings, account.get("platform", ""), count=1, now=now,
                             taken=taken_times(store, account.get("platform", ""), now))
        when = parse_dt(slot[0]["at"]) if slot else now + timedelta(days=1)
        new = store.create_post(
            {"base_text": post.get("base_text", ""), "media": post.get("media") or [],
             "thread": post.get("thread") or [], "status": "scheduled", "created_by": "builtin_agent"},
            [{"account_id": t["account_id"], "text_override": t.get("text_override"),
              "first_comment": t.get("first_comment"),
              "options": {k: v for k, v in (t.get("options") or {}).items() if k not in ("reschedule", "cancel")},
              "scheduled_at": when,
              "next_attempt_at": now if account.get("platform") == "youtube" else when,
              "status": "scheduled"}])
        store.patch("reposts", {"id": f"eq.{r['id']}"}, {"status": "scheduled", "new_post_id": new["id"]})
        activity.log(store, "builtin_agent", "repost_scheduled", "post", new["id"], at=when.isoformat())
        made += 1
    return made
