"""Publish due posts. Called by a scheduled job every few minutes.

Rules (from the build plan):
- The pause switch stops everything.
- A platform switched off (or an account switched off) holds its posts.
- X posts are held when they would pass the monthly spend limit.
- A failed post is retried 3 times, 5 minutes apart (15 minutes), then marked
  failed and sent to Telegram.
- Platforms that schedule natively (YouTube) are uploaded as soon as they are
  scheduled, with the publish time handed to the platform.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from .adapters import AdapterError, MediaRef, PlatformDisabled, PostRequest, build_adapter, ensure_enabled
from .adapters.base import Adapter
from .crypto import TokenCipher
from .notify import Notifier
from .store import Store, parse_dt, utcnow

MAX_RETRIES = 3
RETRY_DELAY = timedelta(minutes=5)

AdapterFactory = Callable[[str, dict[str, Any]], Adapter]


def build_request(post: dict[str, Any], target: dict[str, Any], adapter: Adapter, now: datetime) -> PostRequest:
    media = [MediaRef(**m) for m in (post.get("media") or [])]
    scheduled = parse_dt(target.get("scheduled_at"))
    publish_at = scheduled if adapter.native_scheduling and scheduled and scheduled > now else None
    return PostRequest(
        text=target.get("text_override") or post.get("base_text") or "",
        media=media,
        publish_at=publish_at,
        first_comment=target.get("first_comment"),
        thread=list(post.get("thread") or []),
        options=dict(target.get("options") or {}),
    )


def publish_due(
    store: Store,
    cipher: TokenCipher,
    notifier: Notifier,
    *,
    now: datetime | None = None,
    adapter_factory: AdapterFactory = build_adapter,
) -> list[dict[str, Any]]:
    now = now or utcnow()
    settings = store.get_settings()
    if settings.get("paused"):
        return []
    switches = settings.get("platform_enabled") or {}
    outcomes = []
    for target in store.due_targets(now):
        outcomes.append(_publish_one(store, cipher, notifier, settings, switches, target, now, adapter_factory))
    return outcomes


def _publish_one(store, cipher, notifier, settings, switches, target, now, adapter_factory):
    tid = target["id"]
    account = store.get_account(target["account_id"])
    post = store.get_post(target["post_id"])
    if not account or not post:
        return store.update_target(tid, {"status": "failed", "last_error": "account or post missing"})
    try:
        ensure_enabled(switches, account)
    except PlatformDisabled as exc:
        return store.update_target(tid, {"status": "held", "last_error": str(exc)})

    if not store.claim_target(tid):
        return {**target, "skipped": "claimed by another run"}

    creds = cipher.decrypt(account["credentials_encrypted"])
    adapter = adapter_factory(account["platform"], creds)
    req = build_request(post, target, adapter, now)

    if account["platform"] == "x":
        cost = adapter.estimate_cost_usd(req)
        spent = float(settings.get("x_spend_month_usd") or 0)
        limit = float(settings.get("x_monthly_limit_usd") or 0)
        if spent + cost > limit:
            msg = f"X spend limit reached (${spent:.2f} of ${limit:.2f}); post held"
            notifier.send(f"DotPost: {msg}.")
            return store.update_target(tid, {"status": "held", "last_error": msg})

    try:
        result = adapter.publish(req)
    except AdapterError as exc:
        return _handle_failure(store, notifier, account, target, exc, now)
    finally:
        if adapter.credentials_changed:
            store.update_account(account["id"], {"credentials_encrypted": cipher.encrypt(adapter.credentials)})

    if result.cost_usd:
        store.update_settings({"x_spend_month_usd": float(settings.get("x_spend_month_usd") or 0) + result.cost_usd})
        settings["x_spend_month_usd"] = float(settings.get("x_spend_month_usd") or 0) + result.cost_usd
    updated = store.update_target(tid, {
        "status": "platform_scheduled" if result.status == "scheduled" else "posted",
        "platform_post_id": result.platform_post_id,
        "platform_url": result.url,
        "cost_usd": result.cost_usd,
        "posted_at": now if result.status == "posted" else None,
        "last_error": result.extra.get("first_comment_error"),
    })
    _refresh_post_status(store, post["id"])
    return updated


def _handle_failure(store, notifier, account, target, exc: AdapterError, now):
    retries = int(target.get("retry_count") or 0)
    if exc.retryable and retries < MAX_RETRIES:
        return store.update_target(target["id"], {
            "status": "scheduled",
            "retry_count": retries + 1,
            "next_attempt_at": now + RETRY_DELAY,
            "last_error": str(exc)[:1000],
        })
    notifier.send(
        f"DotPost: a {account['platform']} post to {account.get('handle')} failed"
        f"{' after 3 retries' if exc.retryable else ''}.\n{str(exc)[:500]}"
    )
    updated = store.update_target(target["id"], {"status": "failed", "last_error": str(exc)[:1000]})
    _refresh_post_status(store, target["post_id"])
    return updated


def _refresh_post_status(store: Store, post_id: str) -> None:
    statuses = {t["status"] for t in store.list_targets(post_id)}
    if statuses and statuses <= {"posted", "platform_scheduled"}:
        store.update_post(post_id, {"status": "posted" if statuses == {"posted"} else "scheduled"})
    elif "failed" in statuses and not statuses & {"scheduled", "posting"}:
        store.update_post(post_id, {"status": "failed"})
