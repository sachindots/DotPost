"""Approvals: drafts, comment replies and reposts wait here for SacD's yes.

Only the owner decides, from Telegram (chat id checked) or the dashboard. The
same decide() is used by both, so the rules are the same everywhere.
"""

from __future__ import annotations

from typing import Any

from . import activity
from .adapters import platform_enabled
from .notify import Notifier
from .store import Store, utcnow

KINDS = {"p": "post", "c": "comment_reply", "r": "repost"}
CODES = {v: k for k, v in KINDS.items()}


def request_approval(store: Store, notifier: Notifier, kind: str, item_id: str, summary: str) -> None:
    """Ask in Telegram with Approve / Reject buttons and record the open approval."""
    code = CODES[kind]
    open_rows = store.select("approvals", {"kind": f"eq.{kind}", "item_id": f"eq.{item_id}",
                                           "decision": "is.null"})
    if open_rows:
        return  # already asked
    message_id = notifier.send(summary[:3500], [[("Approve", f"ap:{code}:{item_id}"),
                                                 ("Reject", f"rj:{code}:{item_id}")]])
    store.insert("approvals", {"kind": kind, "item_id": item_id, "summary": summary[:1000],
                               "telegram_message_id": message_id})


def _close(store: Store, notifier: Notifier, kind: str, item_id: str, approved: bool) -> None:
    now = utcnow()
    for row in store.select("approvals", {"kind": f"eq.{kind}", "item_id": f"eq.{item_id}",
                                          "decision": "is.null"}):
        store.patch("approvals", {"id": f"eq.{row['id']}"},
                    {"decision": "approved" if approved else "rejected", "decided_at": now})
        if row.get("telegram_message_id"):
            mark = "Approved" if approved else "Rejected"
            notifier.edit(row["telegram_message_id"], f"{mark}.\n\n{row.get('summary') or ''}"[:3900])


class DecisionError(Exception):
    pass


def decide(store: Store, notifier: Notifier, kind: str, item_id: str, approved: bool,
           *, edited_text: str | None = None) -> dict[str, Any]:
    """Apply SacD's decision. Callers must already have checked it is the owner."""
    if kind == "post":
        post = store.get_post(item_id)
        if not post:
            raise DecisionError("no such post")
        if not any(t["status"] == "draft" for t in store.list_targets(item_id)):
            raise DecisionError("already decided")
        switches = store.get_settings().get("platform_enabled") or {}
        live = False
        for t in store.list_targets(item_id):
            if t["status"] != "draft":
                live = live or t["status"] not in ("cancelled", "failed")
                continue
            if approved:
                account = store.get_account(t["account_id"]) or {}
                on = platform_enabled(switches, account.get("platform", "x")) and account.get("enabled", True)
                store.update_target(t["id"], {"status": "scheduled" if on else "held",
                                              "last_error": None if on else "platform is switched off"})
                live = True
            else:
                store.update_target(t["id"], {"status": "cancelled"})
        new_status = "scheduled" if approved else ("scheduled" if live else "cancelled")
        result = store.update_post(item_id, {"status": new_status})
    elif kind == "comment_reply":
        rows = store.select("comments", {"id": f"eq.{item_id}"})
        if not rows:
            raise DecisionError("no such comment")
        if rows[0]["reply_status"] != "drafted":
            raise DecisionError("already decided")
        fields: dict[str, Any] = {"reply_status": "approved" if approved else "rejected"}
        if approved and edited_text:
            fields["reply_draft"] = edited_text
        result = store.patch("comments", {"id": f"eq.{item_id}"}, fields)[0]
    elif kind == "repost":
        rows = store.select("reposts", {"id": f"eq.{item_id}"})
        if not rows:
            raise DecisionError("no such repost suggestion")
        if rows[0]["status"] != "suggested":
            raise DecisionError("already decided")
        result = store.patch("reposts", {"id": f"eq.{item_id}"},
                             {"status": "approved" if approved else "rejected"})[0]
    else:
        raise DecisionError(f"unknown kind {kind}")
    _close(store, notifier, kind, item_id, approved)
    activity.log(store, "owner", "approved" if approved else "rejected", kind, item_id)
    return result
