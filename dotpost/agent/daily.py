"""The built-in agent's daily run, on the free open model.

It does the routine work so SacD doesn't have to, and only through the DotPost
API with the agent key, so the usual rules hold: on "drafts" accounts the posts
it makes wait for SacD's yes in Telegram, and comment replies always do.

1. Draft replies to new comments (spam and comments that need no answer are skipped).
2. Turn ready clips from the laptop helper into posts at good times.
3. Record what it did in agent_runs and the activity log.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from ..client import DotPostClient, DotPostError
from ..store import Store, parse_dt, utcnow
from . import writer
from .provider import EchoProvider, Provider

CLIP_PLATFORM = {"short": "youtube", "reel": "instagram", "x_clip": "x", "linkedin_clip": "linkedin"}
MAX_REPLIES = 20
MAX_CLIP_POSTS = 5
COMMENT_AGE = timedelta(days=14)


def _voice(store: Store) -> list[str]:
    return [v["body"] for v in store.select("voice_samples", order="created_at.desc", limit=12)]


def draft_comment_replies(store: Store, client: DotPostClient, provider: Provider) -> list[str]:
    if isinstance(provider, EchoProvider):
        return []  # no model: SacD writes replies in the dashboard
    samples = _voice(store)
    saved = [r["body"] for r in store.select("saved_replies")]
    done = []
    cutoff = utcnow() - COMMENT_AGE
    for c in store.select("comments", {"reply_status": "eq.none"}, order="created_at.asc", limit=100):
        if len(done) >= MAX_REPLIES:
            break
        seen = parse_dt(c.get("commented_at") or c.get("created_at"))
        if seen and seen < cutoff:
            continue
        target = store.select("post_targets", {"id": f"eq.{c['target_id']}"})
        post = store.get_post(target[0]["post_id"]) if target else None
        post_text = (target[0].get("text_override") if target else None) or (post or {}).get("base_text") or ""
        reply = writer.draft_reply(provider, samples, c.get("body") or "", post_text, saved)
        if not reply:
            store.patch("comments", {"id": f"eq.{c['id']}"}, {"reply_status": "rejected"})
            continue
        try:
            client.post(f"/comments/{c['id']}/draft-reply", {"text": reply})
            done.append(c["id"])
        except DotPostError:
            continue
    return done


def post_ready_clips(store: Store, client: DotPostClient, provider: Provider) -> list[str]:
    accounts = [a for a in client.get("/accounts") if a.get("enabled", True)]
    switches = client.get("/platforms")
    samples = _voice(store)
    made = []
    for m in store.select("media", {"status": "eq.ready"}, order="created_at.asc", limit=50):
        if len(made) >= MAX_CLIP_POSTS:
            break
        platform = CLIP_PLATFORM.get(m["kind"])
        if not platform or not switches.get(platform):
            continue
        targets_for = [a for a in accounts if a["platform"] == platform]
        if not targets_for:
            continue
        spec = m.get("spec") or {}
        notes = "\n".join(x for x in [m.get("title"), spec.get("notes")] if x) or "New clip"
        caption = writer.draft_caption(provider, samples, notes, platform)["text"] or notes
        options: dict[str, Any] = {}
        if platform == "youtube":
            meta = writer.youtube_metadata(provider, samples, notes, is_short=True, duration_s=spec.get("duration_s"))
            title = meta["title"][:91]
            options = {"title": title if "#shorts" in title.lower() else f"{title} #Shorts",
                       "description": meta["description"], "tags": meta["tags"]}
        times = client.get("/suggest-times", platform=platform, count=1)
        if not times:
            continue
        try:
            created = client.post("/posts", {
                "text": caption, "scheduled_at": times[0]["at"],
                "media": [{"kind": "video", "media_id": m["id"]}],
                "targets": [{"account_id": a["id"], "options": options} for a in targets_for]})
        except DotPostError as exc:
            store.patch("media", {"id": f"eq.{m['id']}"}, {"error": str(exc)[:500]})
            continue
        made.append(created["id"])
    return made


def run_daily(store: Store, client: DotPostClient, provider: Provider) -> dict[str, Any]:
    settings = store.get_settings()
    if settings.get("paused") or settings.get("agent_enabled") is False:
        result = {"skipped": "paused" if settings.get("paused") else "agent switched off"}
    else:
        result = {"replies_drafted": draft_comment_replies(store, client, provider),
                  "posts_made": post_ready_clips(store, client, provider)}
    store.insert("agent_runs", {"agent": "builtin_agent", "task": "daily",
                                "tools_called": [], "result": str(result)[:2000]})
    return result
