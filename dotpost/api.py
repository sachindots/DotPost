"""DotPost HTTP API. Every MCP tool is a thin wrapper over one of these routes, so
Claude Code, the built-in agent and scripts all follow the same rules:

- Agents (X-API-Key) can create and change posts. On an account set to "drafts",
  what an agent writes waits for SacD's yes; on "queue" it is scheduled.
- Only SacD (Supabase sign-in on the allowlist) approves, resumes after a pause,
  switches a platform on, or adds accounts. Agents may pause or switch off.
- Every change is written to the activity log.

Run locally:  uvicorn dotpost.api:app --reload
"""

from __future__ import annotations

import hmac
import os
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import __version__, activity, analytics, links, scheduling
from .adapters import MediaRef, Platform, PostRequest, build_adapter, platform_enabled
from .agent import writer
from .agent.provider import EchoProvider, Provider, provider_from_settings
from .approvals import DecisionError, decide, request_approval
from .auth import Principal, make_principal_dependency
from .config import Settings, load_dotenv
from .connections import get_connection, save_connection
from .crypto import TokenCipher
from .drive import Drive
from .engagement import suggest_reposts
from .notify import Notifier, notifier_from_settings
from .publisher import media_ref, publish_due
from .store import MemoryStore, Store, SupabaseStore, parse_dt, public_account, utcnow

ON_PLATFORM = ("posting", "posted")
DRIVE_PLACEHOLDER = "https://drive.google.com/file/d/"


class MediaIn(BaseModel):
    kind: Literal["video", "image"]
    url: str | None = None
    path: str | None = None
    drive_file_id: str | None = None
    media_id: str | None = None  # a row in the media table (from the laptop helper)
    mime_type: str | None = None


class TargetIn(BaseModel):
    account_id: str
    text: str | None = None  # per-platform override of the caption
    first_comment: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class PostIn(BaseModel):
    text: str
    media: list[MediaIn] = Field(default_factory=list)
    thread: list[str] = Field(default_factory=list)
    scheduled_at: datetime | None = None  # timezone-aware; empty means as soon as possible
    targets: list[TargetIn]


class PostPatch(BaseModel):
    text: str | None = None
    media: list[MediaIn] | None = None
    thread: list[str] | None = None
    targets: list[TargetIn] | None = None  # changes for accounts already on the post


class WhenIn(BaseModel):
    scheduled_at: datetime


class AccountIn(BaseModel):
    platform: Platform
    handle: str
    external_id: str | None = None
    display_name: str | None = None
    credentials: dict[str, Any]
    agent_power: Literal["drafts", "queue"] = "drafts"


class AccountPatch(BaseModel):
    enabled: bool | None = None
    agent_power: Literal["drafts", "queue"] | None = None


class SwitchIn(BaseModel):
    enabled: bool


class CutsIn(BaseModel):
    kinds: list[Literal["short", "reel", "x_clip", "linkedin_clip"]]
    start_s: float | None = None
    end_s: float | None = None
    notes: str | None = None


class MediaRegisterIn(BaseModel):
    kind: Literal["long", "short", "reel", "x_clip", "linkedin_clip", "image", "cover"]
    title: str | None = None
    drive_file_id: str | None = None
    public_url: str | None = None
    path: str | None = None  # a file on this computer: uploaded to Drive first
    mime_type: str | None = None


class CaptionIn(BaseModel):
    notes: str
    platform: Platform


class HashtagsIn(BaseModel):
    text: str
    platform: Platform
    count: int = 10


class YouTubeMetaIn(BaseModel):
    notes: str
    is_short: bool = False
    duration_s: float | None = None


class VoiceIn(BaseModel):
    body: str
    source: Literal["post", "script", "manual"] = "manual"
    platform: Platform | None = None


class HashtagSetIn(BaseModel):
    name: str
    items: list[str]


class SavedReplyIn(BaseModel):
    name: str
    body: str


class CoverIn(BaseModel):
    drive_file_id: str | None = None
    url: str | None = None
    media_id: str | None = None


class ReplyDraftIn(BaseModel):
    text: str


class IdeaIn(BaseModel):
    body: str
    tags: list[str] = Field(default_factory=list)


class PromoteIn(BaseModel):
    targets: list[TargetIn]
    text: str | None = None
    scheduled_at: datetime | None = None


class LinkIn(BaseModel):
    url: str
    post_id: str | None = None


class DecisionIn(BaseModel):
    approved: bool
    text: str | None = None  # an edited reply, for comment replies


def create_app(settings: Settings, store: Store, notifier: Notifier,
               provider: Provider | None = None, drive_factory=Drive) -> FastAPI:
    app = FastAPI(title="DotPost", version=__version__)
    cipher = TokenCipher(settings.token_key)
    principal = make_principal_dependency(settings)
    model = provider or EchoProvider()

    def tz() -> ZoneInfo:
        return ZoneInfo(store.get_settings().get("timezone") or settings.timezone or "Asia/Kolkata")

    def owner_only(p: Principal) -> None:
        if not p.is_owner:
            raise HTTPException(403, "only the owner can do this")

    def log(p: Principal, action: str, item_type: str | None = None, item_id: Any = None, **detail):
        activity.log(store, p.actor, action, item_type, item_id, **detail)

    def need_post(post_id: str) -> dict[str, Any]:
        post = store.get_post(post_id)
        if not post:
            raise HTTPException(404, "no such post")
        return post

    def need_row(table: str, row_id: str, what: str) -> dict[str, Any]:
        rows = store.select(table, {"id": f"eq.{row_id}"})
        if not rows:
            raise HTTPException(404, f"no such {what}")
        return rows[0]

    def need_target(target_id: str) -> dict[str, Any]:
        return need_row("post_targets", target_id, "target")

    def voice() -> list[str]:
        return [v["body"] for v in store.select("voice_samples", order="created_at.desc", limit=12)]

    def to_drive(path: str, mime_type: str | None) -> dict[str, Any] | None:
        """Copy a file on this computer to Drive, so the cloud job can post it."""
        creds = get_connection(store, cipher, "google_drive")
        if not creds:
            return None
        drive = drive_factory(creds)
        up = drive.upload(path, folder_id=settings.drive_folder_id or None, mime_type=mime_type)
        if getattr(drive, "credentials_changed", False):
            save_connection(store, cipher, "google_drive", drive.credentials)
        return up

    def media_refs(items: list[MediaIn]) -> list[dict[str, Any]]:
        out = []
        for m in items:
            d = m.model_dump(exclude_none=True)
            if m.media_id:
                row = need_row("media", m.media_id, f"media {m.media_id}")
                d.update({k: v for k, v in {"drive_file_id": row.get("drive_file_id"),
                                            "url": row.get("public_url"),
                                            "mime_type": row.get("mime_type")}.items() if v})
            elif m.path and not (m.url or m.drive_file_id):
                if not os.path.isfile(m.path):
                    raise HTTPException(422, f"file not found on this computer: {m.path}")
                up = to_drive(m.path, m.mime_type)
                if up:  # without Drive the file only posts from this computer
                    d.update({"drive_file_id": up["id"], "mime_type": m.mime_type or up.get("mimeType")})
                    d.pop("path")
            out.append(d)
        return out

    def problems_for(account: dict, text: str, media: list[dict], when, t: TargetIn, thread) -> list[str]:
        adapter = build_adapter(account["platform"], {})
        refs = []
        for m in media:
            r = media_ref(m)
            if r.drive_file_id and not r.url:  # downloaded at post time; check it like a link
                r = MediaRef(kind=r.kind, url=DRIVE_PLACEHOLDER + r.drive_file_id, mime_type=r.mime_type)
            refs.append(r)
        options = dict(t.options)
        drive = any(m.get("drive_file_id") for m in media)
        req = PostRequest(text=text, media=refs, publish_at=when, first_comment=t.first_comment,
                          thread=thread, options=options)
        found = adapter.validate(req)
        if drive:
            found = [x for x in found if "local file" not in x]
        return found

    def first_status(p: Principal, account: dict, switches: dict) -> tuple[str, str | None]:
        if not p.is_owner and account.get("agent_power", "drafts") == "drafts":
            return "draft", None
        on = platform_enabled(switches, account["platform"]) and account.get("enabled", True)
        return ("scheduled", None) if on else ("held", f"{account['platform']} is switched off")

    def ask_approval(post_id: str) -> None:
        post = store.get_post(post_id) or {}
        drafts = [t for t in store.list_targets(post_id) if t["status"] == "draft"]
        if not drafts:
            return
        names = []
        for t in drafts:
            a = store.get_account(t["account_id"]) or {}
            names.append(f"{a.get('platform')} @{a.get('handle')}")
        when = parse_dt(drafts[0]["scheduled_at"])
        local = when.astimezone(tz()).strftime("%a %d %b, %I:%M %p") if when else "soon"
        text = (drafts[0].get("text_override") or post.get("base_text") or "")[:700]
        request_approval(store, notifier, "post", post_id,
                         f"New post for {', '.join(names)} on {local}:\n\n{text}")

    @app.get("/health")
    def health():
        return {"ok": True, "version": __version__}

    # ---- control ----------------------------------------------------------
    @app.get("/status")
    def status(p: Principal = Depends(principal)):
        s = store.get_settings()
        return {
            "paused": s.get("paused", False),
            "platforms": s.get("platform_enabled", {}),
            "agent_enabled": s.get("agent_enabled", True),
            "x_spend_month_usd": s.get("x_spend_month_usd", 0),
            "x_monthly_limit_usd": s.get("x_monthly_limit_usd", 0),
            "failures": len(store.list_failures()),
            "waiting_for_approval": len(store.select("approvals", {"decision": "is.null"})),
            "you_are": p.actor,
        }

    @app.post("/control/pause")
    def pause(p: Principal = Depends(principal)):
        store.update_settings({"paused": True})
        notifier.send(f"DotPost paused by {p.actor}.")
        log(p, "pause")
        return {"paused": True}

    @app.post("/control/resume")
    def resume(p: Principal = Depends(principal)):
        owner_only(p)  # an agent can stop posting, never restart it
        store.update_settings({"paused": False})
        log(p, "resume")
        return {"paused": False}

    @app.get("/failures")
    def failures(p: Principal = Depends(principal)):
        return store.list_failures()

    @app.post("/targets/{target_id}/retry")
    def retry(target_id: str, p: Principal = Depends(principal)):
        t = need_target(target_id)
        if t["status"] not in ("failed", "held"):
            raise HTTPException(409, f"this post is {t['status']}, not failed or held")
        account = store.get_account(t["account_id"]) or {}
        switches = store.get_settings().get("platform_enabled") or {}
        if not (platform_enabled(switches, account.get("platform", "x")) and account.get("enabled", True)):
            raise HTTPException(409, f"{account.get('platform')} is switched off; SacD switches it on first")
        log(p, "retry", "target", target_id)
        return store.update_target(target_id, {"status": "scheduled", "retry_count": 0,
                                               "next_attempt_at": utcnow(), "last_error": None})

    # ---- platform switches ------------------------------------------------
    @app.get("/platforms")
    def platforms(p: Principal = Depends(principal)):
        return store.get_settings().get("platform_enabled", {})

    @app.put("/platforms/{platform}")
    def set_platform(platform: Platform, body: SwitchIn, p: Principal = Depends(principal)):
        if body.enabled:
            owner_only(p)  # agents may switch a platform off, only SacD switches one on
        switches = dict(store.get_settings().get("platform_enabled") or {})
        switches[platform.value] = body.enabled
        store.update_settings({"platform_enabled": switches})
        log(p, "platform_on" if body.enabled else "platform_off", "platform", platform.value)
        return switches

    # ---- accounts ---------------------------------------------------------
    @app.get("/accounts")
    def accounts(p: Principal = Depends(principal)):
        return [public_account(a) for a in store.list_accounts()]

    @app.get("/accounts/{account_id}")
    def account(account_id: str, p: Principal = Depends(principal)):
        a = store.get_account(account_id)
        if not a:
            raise HTTPException(404, "no such account")
        switches = store.get_settings().get("platform_enabled") or {}
        return {**public_account(a), "platform_on": platform_enabled(switches, a["platform"]),
                "agent_posts_wait_for_approval": a.get("agent_power", "drafts") == "drafts"}

    @app.post("/accounts", status_code=201)
    def add_account(body: AccountIn, p: Principal = Depends(principal)):
        owner_only(p)
        row = store.create_account({
            "platform": body.platform.value,
            "handle": body.handle,
            "external_id": body.external_id,
            "display_name": body.display_name,
            "agent_power": body.agent_power,
            "credentials_encrypted": cipher.encrypt(body.credentials),
        })
        log(p, "account_added", "account", row["id"], platform=body.platform.value)
        return public_account(row)

    @app.patch("/accounts/{account_id}")
    def patch_account(account_id: str, body: AccountPatch, p: Principal = Depends(principal)):
        owner_only(p)
        if not store.get_account(account_id):
            raise HTTPException(404, "no such account")
        fields = body.model_dump(exclude_none=True)
        log(p, "account_changed", "account", account_id, **fields)
        return public_account(store.update_account(account_id, fields))

    # ---- media ------------------------------------------------------------
    @app.get("/media")
    def list_media(status: str | None = None, kind: str | None = None, limit: int = 50,
                   p: Principal = Depends(principal)):
        filters = {}
        if status:
            filters["status"] = f"eq.{status}"
        if kind:
            filters["kind"] = f"eq.{kind}"
        return store.select("media", filters, order="created_at.desc", limit=min(limit, 200))

    @app.get("/media/{media_id}")
    def get_media(media_id: str, p: Principal = Depends(principal)):
        row = need_row("media", media_id, "media")
        return {**row, "cuts": store.select("media", {"parent_id": f"eq.{media_id}"}, order="created_at.asc")}

    @app.post("/media", status_code=201)
    def register_media(body: MediaRegisterIn, p: Principal = Depends(principal)):
        fields = body.model_dump(exclude_none=True)
        path = fields.pop("path", None)
        if path:
            if not os.path.isfile(path):
                raise HTTPException(422, f"file not found on this computer: {path}")
            up = to_drive(path, body.mime_type)
            if not up:
                raise HTTPException(409, "Google Drive is not connected yet (scripts/drive_auth.py)")
            fields.update({"drive_file_id": up["id"], "source_path": path,
                           "size_bytes": int(up.get("size") or os.path.getsize(path)),
                           "mime_type": body.mime_type or up.get("mimeType")})
        if not (fields.get("drive_file_id") or fields.get("public_url")):
            raise HTTPException(422, "give a path on this computer, a Drive file id or a public URL")
        row = store.insert("media", {**fields, "status": "ready"})[0]
        log(p, "media_added", "media", row["id"], kind=body.kind)
        return row

    @app.post("/media/{media_id}/cuts", status_code=201)
    def request_cuts(media_id: str, body: CutsIn, p: Principal = Depends(principal)):
        row = need_row("media", media_id, "media")
        if row["kind"] != "long":
            raise HTTPException(422, "cuts are made from a long video")
        spec = {k: v for k, v in {"start_s": body.start_s, "end_s": body.end_s,
                                  "notes": body.notes}.items() if v is not None}
        made = [store.insert("media", {"kind": kind, "parent_id": media_id, "status": "cut_requested",
                                       "title": row.get("title"), "spec": spec})[0]
                for kind in dict.fromkeys(body.kinds)]
        log(p, "cuts_requested", "media", media_id, kinds=list(dict.fromkeys(body.kinds)))
        return made

    @app.get("/media/{media_id}/cuts")
    def cut_status(media_id: str, p: Principal = Depends(principal)):
        need_row("media", media_id, "media")
        return store.select("media", {"parent_id": f"eq.{media_id}"}, order="created_at.asc")

    # ---- posts ------------------------------------------------------------
    @app.post("/posts", status_code=201)
    def create_post(body: PostIn, p: Principal = Depends(principal)):
        if not body.targets:
            raise HTTPException(422, "a post needs at least one target account")
        when = body.scheduled_at or utcnow()
        if when.tzinfo is None:
            raise HTTPException(422, "scheduled_at must include a timezone")
        switches = store.get_settings().get("platform_enabled") or {}
        found: dict[str, list[str]] = {}
        checked = []
        for t in body.targets:
            account = store.get_account(t.account_id)
            if not account:
                raise HTTPException(404, f"no such account {t.account_id}")
            checked.append((t, account))
        media = media_refs(body.media)
        rows = []
        for t, account in checked:
            problems = problems_for(account, t.text or body.text, media, body.scheduled_at, t, body.thread)
            if problems:
                found[account["platform"]] = problems
            status_, err = first_status(p, account, switches)
            native = build_adapter(account["platform"], {}).native_scheduling
            rows.append({
                "account_id": account["id"],
                "text_override": t.text,
                "first_comment": t.first_comment,
                "options": t.options,
                "scheduled_at": when,
                # native schedulers upload right away and hand the time to the platform
                "next_attempt_at": utcnow() if native else when,
                "status": status_,
                "last_error": err,
            })
        if found:
            raise HTTPException(422, {"problems": found})
        post_status = "draft" if any(r["status"] == "draft" for r in rows) else "scheduled"
        post = store.create_post({
            "base_text": body.text,
            "media": media,
            "thread": body.thread,
            "status": post_status,
            "created_by": p.actor,
        }, rows)
        for m in body.media:
            if m.media_id:
                store.patch("media", {"id": f"eq.{m.media_id}"}, {"status": "used"})
        log(p, "create_post", "post", post["id"], status=post_status, at=when.isoformat())
        if post_status == "draft":
            ask_approval(post["id"])
        return post

    @app.get("/posts")
    def list_posts(limit: int = 50, status: str | None = None, p: Principal = Depends(principal)):
        posts = store.list_posts(min(limit, 200))
        return [x for x in posts if not status or x.get("status") == status]

    @app.get("/posts/{post_id}")
    def get_post(post_id: str, p: Principal = Depends(principal)):
        post = need_post(post_id)
        return {**post, "targets": store.list_targets(post_id)}

    @app.patch("/posts/{post_id}")
    def update_post(post_id: str, body: PostPatch, p: Principal = Depends(principal)):
        need_post(post_id)
        targets = store.list_targets(post_id)
        if any(t["status"] in ON_PLATFORM or t.get("platform_post_id") for t in targets):
            raise HTTPException(409, "part of this post is already on a platform; make a new post instead")
        fields: dict[str, Any] = {}
        if body.text is not None:
            fields["base_text"] = body.text
        if body.media is not None:
            fields["media"] = media_refs(body.media)
        if body.thread is not None:
            fields["thread"] = body.thread
        by_account = {t["account_id"]: t for t in targets}
        for t in body.targets or []:
            if t.account_id not in by_account:
                raise HTTPException(422, f"account {t.account_id} is not part of this post")
        if fields:
            store.update_post(post_id, fields)
        for t in body.targets or []:
            old = by_account[t.account_id]
            store.update_target(old["id"], {"text_override": t.text, "first_comment": t.first_comment,
                                            "options": {**(old.get("options") or {}), **t.options}})
        if not p.is_owner:
            # an agent's change on a "drafts" account waits for SacD again
            for t in store.list_targets(post_id):
                account = store.get_account(t["account_id"]) or {}
                if t["status"] in ("scheduled", "held") and account.get("agent_power", "drafts") == "drafts":
                    store.update_target(t["id"], {"status": "draft"})
            if any(t["status"] == "draft" for t in store.list_targets(post_id)):
                store.update_post(post_id, {"status": "draft"})
                for row in store.select("approvals", {"kind": "eq.post", "item_id": f"eq.{post_id}",
                                                      "decision": "is.null"}):
                    if row.get("telegram_message_id"):
                        notifier.edit(row["telegram_message_id"], "Changed since; a new request follows.")
                    store.remove("approvals", {"id": f"eq.{row['id']}"})
                ask_approval(post_id)
        log(p, "update_post", "post", post_id)
        return {**store.get_post(post_id), "targets": store.list_targets(post_id)}

    @app.delete("/posts/{post_id}")
    def delete_post(post_id: str, p: Principal = Depends(principal)):
        """Cancel what hasn't gone out. Published posts stay up; delete those on the platform."""
        need_post(post_id)
        kept = []
        for t in store.list_targets(post_id):
            if t["status"] in ON_PLATFORM:
                kept.append(t["id"])
            elif t.get("platform_post_id"):
                # uploaded to YouTube with a publish time: keep it private there, drop the time
                store.update_target(t["id"], {"status": "scheduled", "next_attempt_at": utcnow(),
                                              "options": {**(t.get("options") or {}), "cancel": True}})
            elif t["status"] != "cancelled":
                store.update_target(t["id"], {"status": "cancelled"})
        for row in store.select("approvals", {"kind": "eq.post", "item_id": f"eq.{post_id}",
                                              "decision": "is.null"}):
            store.remove("approvals", {"id": f"eq.{row['id']}"})
        if not kept:
            store.update_post(post_id, {"status": "cancelled"})
        log(p, "cancel_post", "post", post_id)
        return {"cancelled": True, "already_published": kept}

    def move(t: dict, when: datetime, p: Principal) -> dict:
        if when.tzinfo is None:
            raise HTTPException(422, "scheduled_at must include a timezone")
        if when < utcnow():
            raise HTTPException(422, "that time has passed")
        if t["status"] in ("posting", "posted", "cancelled"):
            raise HTTPException(409, f"a {t['status']} post can't be moved")
        account = store.get_account(t["account_id"]) or {}
        native = build_adapter(account.get("platform", "x"), {}).native_scheduling
        fields: dict[str, Any] = {"scheduled_at": when, "next_attempt_at": utcnow() if native else when}
        if t.get("platform_post_id"):  # already on YouTube: change its publish time there
            fields.update({"status": "scheduled", "options": {**(t.get("options") or {}), "reschedule": True}})
        log(p, "move", "target", t["id"], to=when.isoformat())
        return store.update_target(t["id"], fields)

    @app.post("/posts/{post_id}/schedule")
    def schedule_post(post_id: str, body: WhenIn, p: Principal = Depends(principal)):
        need_post(post_id)
        return {"moved": [move(t, body.scheduled_at, p) for t in store.list_targets(post_id)
                          if t["status"] not in ("posted", "cancelled")]}

    @app.post("/targets/{target_id}/move")
    def move_target(target_id: str, body: WhenIn, p: Principal = Depends(principal)):
        return move(need_target(target_id), body.scheduled_at, p)

    @app.get("/calendar")
    def calendar(start: date | None = None, days: int = 7, p: Principal = Depends(principal)):
        zone = tz()
        first = start or utcnow().astimezone(zone).date()
        lo = datetime.combine(first, datetime.min.time(), zone)
        hi = lo + timedelta(days=max(1, min(days, 62)))
        rows = store.select("post_targets", {"scheduled_at": f"gte.{lo.isoformat()}"}, order="scheduled_at.asc")
        accounts_by_id = {a["id"]: a for a in store.list_accounts()}
        items = []
        for t in rows:
            when = parse_dt(t["scheduled_at"])
            if when >= hi or t["status"] == "cancelled":
                continue
            post = store.get_post(t["post_id"]) or {}
            a = accounts_by_id.get(t["account_id"], {})
            items.append({"target_id": t["id"], "post_id": t["post_id"], "platform": a.get("platform"),
                          "handle": a.get("handle"), "status": t["status"],
                          "local_time": when.astimezone(zone).isoformat(),
                          "text": (t.get("text_override") or post.get("base_text") or "")[:140]})
        return {"timezone": str(zone), "start": first.isoformat(), "days": days, "items": items}

    @app.get("/suggest-times")
    def suggest(platform: Platform, count: int = 3, p: Principal = Depends(principal)):
        now = utcnow()
        return scheduling.suggest_times(store.get_settings(), platform.value, count=min(count, 20), now=now,
                                        taken=scheduling.taken_times(store, platform.value, now))

    # ---- approvals (only SacD decides) ------------------------------------
    @app.get("/approvals")
    def approvals(p: Principal = Depends(principal)):
        return store.select("approvals", {"decision": "is.null"}, order="created_at.asc")

    @app.post("/posts/{post_id}/approve")
    def approve(post_id: str, p: Principal = Depends(principal)):
        owner_only(p)  # agents never approve their own drafts
        need_post(post_id)
        try:
            return decide(store, notifier, "post", post_id, True)
        except DecisionError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/approvals/{kind}/{item_id}")
    def decide_route(kind: Literal["post", "comment_reply", "repost"], item_id: str, body: DecisionIn,
                     p: Principal = Depends(principal)):
        owner_only(p)
        try:
            return decide(store, notifier, kind, item_id, body.approved, edited_text=body.text)
        except DecisionError as exc:
            raise HTTPException(409 if "already" in str(exc) else 404, str(exc)) from exc

    # ---- writing ----------------------------------------------------------
    @app.post("/writing/caption")
    def caption(body: CaptionIn, p: Principal = Depends(principal)):
        return writer.draft_caption(model, voice(), body.notes, body.platform.value)

    @app.post("/writing/hashtags")
    def hashtags(body: HashtagsIn, p: Principal = Depends(principal)):
        return {"hashtags": writer.suggest_hashtags(model, body.text, body.platform.value, min(body.count, 30))}

    @app.post("/writing/youtube-metadata")
    def yt_meta(body: YouTubeMetaIn, p: Principal = Depends(principal)):
        return writer.youtube_metadata(model, voice(), body.notes, is_short=body.is_short,
                                       duration_s=body.duration_s)

    @app.get("/voice-samples")
    def voice_samples(limit: int = 20, p: Principal = Depends(principal)):
        return store.select("voice_samples", order="created_at.desc", limit=min(limit, 100))

    @app.post("/voice-samples", status_code=201)
    def add_voice(body: VoiceIn, p: Principal = Depends(principal)):
        row = store.insert("voice_samples", {"body": body.body, "source": body.source,
                                             "platform": body.platform.value if body.platform else None})[0]
        log(p, "voice_sample_added", "voice_sample", row["id"])
        return row

    # ---- hashtag sets and saved replies -------------------------------------
    @app.get("/hashtag-sets")
    def hashtag_sets(p: Principal = Depends(principal)):
        return store.select("hashtag_sets", order="name.asc")

    @app.post("/hashtag-sets", status_code=201)
    def save_hashtag_set(body: HashtagSetIn, p: Principal = Depends(principal)):
        items = ["#" + i.strip().lstrip("#") for i in body.items if i.strip().lstrip("#")]
        log(p, "hashtag_set_saved", "hashtag_set", None, name=body.name)
        return store.upsert("hashtag_sets", [{"name": body.name, "items": items}], "name")[0]

    @app.get("/saved-replies")
    def saved_replies(p: Principal = Depends(principal)):
        return store.select("saved_replies", order="name.asc")

    @app.post("/saved-replies", status_code=201)
    def save_reply(body: SavedReplyIn, p: Principal = Depends(principal)):
        log(p, "saved_reply_saved", "saved_reply", None, name=body.name)
        return store.upsert("saved_replies", [{"name": body.name, "body": body.body}], "name")[0]

    # ---- covers -------------------------------------------------------------
    @app.post("/posts/{post_id}/cover")
    def set_cover(post_id: str, body: CoverIn, p: Principal = Depends(principal)):
        need_post(post_id)
        drive_id, url = body.drive_file_id, body.url
        if body.media_id:
            row = need_row("media", body.media_id, "media")
            drive_id, url = row.get("drive_file_id"), row.get("public_url")
        if not (drive_id or url):
            raise HTTPException(422, "give a Drive file id, a URL or a media id")
        changed = []
        for t in store.list_targets(post_id):
            if t["status"] in ON_PLATFORM or t["status"] == "cancelled":
                continue
            platform = (store.get_account(t["account_id"]) or {}).get("platform")
            opts = dict(t.get("options") or {})
            if platform == "youtube" and drive_id:
                opts["thumbnail_drive_id"] = drive_id
                if t.get("platform_post_id"):
                    opts["reschedule"] = True  # sets the thumbnail on the uploaded video
            elif platform == "instagram" and url:
                opts["cover_url"] = url
            else:
                continue
            changed.append(store.update_target(t["id"], {"options": opts})["id"])
        log(p, "set_cover", "post", post_id)
        return {"updated_targets": changed}

    # ---- comments -----------------------------------------------------------
    @app.get("/comments")
    def comments(status: str | None = None, limit: int = 50, p: Principal = Depends(principal)):
        filters = {"reply_status": f"eq.{status}"} if status else {}
        return store.select("comments", filters, order="created_at.desc", limit=min(limit, 200))

    @app.get("/comments/pending")
    def pending_replies(p: Principal = Depends(principal)):
        return store.select("comments", {"reply_status": "eq.drafted"}, order="created_at.asc")

    @app.post("/comments/{comment_id}/draft-reply")
    def draft_reply(comment_id: str, body: ReplyDraftIn, p: Principal = Depends(principal)):
        c = need_row("comments", comment_id, "comment")
        if c["reply_status"] in ("approved", "sent"):
            raise HTTPException(409, f"the reply is already {c['reply_status']}")
        row = store.patch("comments", {"id": f"eq.{comment_id}"},
                          {"reply_draft": body.text[:2000], "reply_status": "drafted"})[0]
        for old in store.select("approvals", {"kind": "eq.comment_reply", "item_id": f"eq.{comment_id}",
                                              "decision": "is.null"}):
            store.remove("approvals", {"id": f"eq.{old['id']}"})
        request_approval(store, notifier, "comment_reply", comment_id,
                         f"Reply to {c.get('author') or 'a comment'}?\n\n"
                         f"They wrote: {(c.get('body') or '')[:500]}\n\nYour reply: {body.text[:800]}")
        log(p, "reply_drafted", "comment", comment_id)
        return row

    # ---- analytics ------------------------------------------------------------
    @app.get("/stats/posts/{target_id}")
    def get_post_stats(target_id: str, p: Principal = Depends(principal)):
        return analytics.post_stats(store, target_id)

    @app.get("/stats/accounts/{account_id}")
    def get_account_stats(account_id: str, p: Principal = Depends(principal)):
        return analytics.account_stats(store, account_id)

    @app.get("/report")
    def get_report(start: date | None = None, end: date | None = None, p: Principal = Depends(principal)):
        end = end or utcnow().astimezone(tz()).date()
        start = start or end - timedelta(days=6)
        return analytics.report(store, start, end)

    @app.get("/best-times")
    def best_times(p: Principal = Depends(principal)):
        s = store.get_settings()
        return {"best_times": s.get("best_times") or {}, "fallback_time": str(s.get("fallback_time") or "19:30"),
                "timezone": s.get("timezone") or settings.timezone}

    @app.post("/reposts/suggest")
    def reposts(p: Principal = Depends(principal)):
        made = suggest_reposts(store, notifier)
        log(p, "reposts_suggested", None, None, count=len(made))
        return made

    @app.get("/reposts")
    def list_reposts(status: str | None = None, p: Principal = Depends(principal)):
        return store.select("reposts", {"status": f"eq.{status}"} if status else {}, order="created_at.desc")

    # ---- ideas ------------------------------------------------------------------
    @app.get("/ideas")
    def ideas(status: str = "open", p: Principal = Depends(principal)):
        return store.select("ideas", {"status": f"eq.{status}"}, order="created_at.desc")

    @app.post("/ideas", status_code=201)
    def create_idea(body: IdeaIn, p: Principal = Depends(principal)):
        row = store.insert("ideas", {"body": body.body, "tags": body.tags})[0]
        log(p, "idea_added", "idea", row["id"])
        return row

    @app.post("/ideas/{idea_id}/promote", status_code=201)
    def promote(idea_id: str, body: PromoteIn, p: Principal = Depends(principal)):
        idea = need_row("ideas", idea_id, "idea")
        post = create_post(PostIn(text=body.text or idea["body"], targets=body.targets,
                                  scheduled_at=body.scheduled_at), p)
        store.patch("ideas", {"id": f"eq.{idea_id}"}, {"status": "used"})
        return post

    # ---- links --------------------------------------------------------------------
    @app.post("/links", status_code=201)
    def short_link(body: LinkIn, p: Principal = Depends(principal)):
        try:
            row = links.create_short_link(store, body.url, settings.link_base, body.post_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        log(p, "short_link", "link", None, code=row["code"])
        return row

    @app.get("/links/{code}")
    def link_info(code: str, p: Principal = Depends(principal)):
        try:
            return links.link_clicks(store, code)
        except KeyError as exc:
            raise HTTPException(404, "no such link") from exc

    # ---- activity -------------------------------------------------------------------
    @app.get("/activity")
    def activity_feed(limit: int = 50, p: Principal = Depends(principal)):
        return store.select("activity_log", order="created_at.desc", limit=min(limit, 200))

    # ---- jobs -------------------------------------------------------------
    @app.post("/jobs/publish-due")
    def run_publish(x_job_secret: str | None = Header(default=None)):
        if not settings.job_secret or not x_job_secret or not hmac.compare_digest(
            x_job_secret, settings.job_secret
        ):
            raise HTTPException(401, "bad job secret")
        results = publish_due(store, cipher, notifier)
        return {"processed": len(results)}

    return app


def store_from_settings(settings: Settings) -> Store:
    if settings.supabase_url and settings.supabase_service_key:
        return SupabaseStore(settings.supabase_url, settings.supabase_service_key)
    return MemoryStore(settings.platform_defaults)


def default_app() -> FastAPI:
    load_dotenv()
    settings = Settings.from_env()
    store = store_from_settings(settings)
    if isinstance(store, MemoryStore) and not settings.token_key:
        # Local trial only: nothing is stored, so a throwaway key is fine.
        settings = Settings(**{**settings.__dict__, "token_key": TokenCipher.generate_key()})
    return create_app(settings, store, notifier_from_settings(settings), provider_from_settings(settings))


def __getattr__(name: str):  # lazy so tests can import the module without env
    if name == "app":
        return default_app()
    raise AttributeError(name)
