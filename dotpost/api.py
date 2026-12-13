"""DotPost HTTP API. Every MCP tool will be a thin wrapper over one of these routes.

Run locally:  uvicorn dotpost.api:app --reload
"""

from __future__ import annotations

import hmac
from datetime import datetime
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import __version__
from .adapters import MediaRef, Platform, PostRequest, build_adapter, platform_enabled
from .auth import Principal, make_principal_dependency
from .config import Settings, load_dotenv
from .crypto import TokenCipher
from .notify import Notifier, notifier_from_settings
from .publisher import publish_due
from .store import MemoryStore, Store, SupabaseStore, public_account, utcnow


class MediaIn(BaseModel):
    kind: Literal["video", "image"]
    url: str | None = None
    path: str | None = None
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


def create_app(settings: Settings, store: Store, notifier: Notifier) -> FastAPI:
    app = FastAPI(title="DotPost", version=__version__)
    cipher = TokenCipher(settings.token_key)
    principal = make_principal_dependency(settings)

    def owner_only(p: Principal) -> None:
        if not p.is_owner:
            raise HTTPException(403, "only the owner can do this")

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
            "x_spend_month_usd": s.get("x_spend_month_usd", 0),
            "x_monthly_limit_usd": s.get("x_monthly_limit_usd", 0),
            "failures": len(store.list_failures()),
        }

    @app.post("/control/pause")
    def pause(p: Principal = Depends(principal)):
        store.update_settings({"paused": True})
        notifier.send(f"DotPost paused by {p.actor}.")
        return {"paused": True}

    @app.post("/control/resume")
    def resume(p: Principal = Depends(principal)):
        owner_only(p)  # an agent can stop posting, never restart it
        store.update_settings({"paused": False})
        return {"paused": False}

    @app.get("/failures")
    def failures(p: Principal = Depends(principal)):
        return store.list_failures()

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
        return switches

    # ---- accounts ---------------------------------------------------------
    @app.get("/accounts")
    def accounts(p: Principal = Depends(principal)):
        return [public_account(a) for a in store.list_accounts()]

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
        return public_account(row)

    @app.patch("/accounts/{account_id}")
    def patch_account(account_id: str, body: AccountPatch, p: Principal = Depends(principal)):
        owner_only(p)
        if not store.get_account(account_id):
            raise HTTPException(404, "no such account")
        fields = body.model_dump(exclude_none=True)
        return public_account(store.update_account(account_id, fields))

    # ---- posts ------------------------------------------------------------
    @app.post("/posts", status_code=201)
    def create_post(body: PostIn, p: Principal = Depends(principal)):
        if not body.targets:
            raise HTTPException(422, "a post needs at least one target account")
        when = body.scheduled_at or utcnow()
        if when.tzinfo is None:
            raise HTTPException(422, "scheduled_at must include a timezone")
        switches = store.get_settings().get("platform_enabled") or {}
        problems: dict[str, list[str]] = {}
        rows = []
        for t in body.targets:
            account = store.get_account(t.account_id)
            if not account:
                raise HTTPException(404, f"no such account {t.account_id}")
            adapter = build_adapter(account["platform"], {})
            req = PostRequest(
                text=t.text or body.text,
                media=[MediaRef(**m.model_dump()) for m in body.media],
                publish_at=body.scheduled_at,
                first_comment=t.first_comment,
                thread=body.thread,
                options=t.options,
            )
            found = adapter.validate(req)
            if found:
                problems[account["platform"]] = found
            drafts = not p.is_owner and account.get("agent_power", "drafts") == "drafts"
            on = platform_enabled(switches, account["platform"]) and account.get("enabled", True)
            rows.append({
                "account_id": account["id"],
                "text_override": t.text,
                "first_comment": t.first_comment,
                "options": t.options,
                "scheduled_at": when,
                # native schedulers upload right away and hand the time to the platform
                "next_attempt_at": utcnow() if adapter.native_scheduling else when,
                "status": "draft" if drafts else ("scheduled" if on else "held"),
                "last_error": None if on else f"{account['platform']} is switched off",
            })
        if problems:
            raise HTTPException(422, {"problems": problems})
        post_status = "draft" if any(r["status"] == "draft" for r in rows) else "scheduled"
        return store.create_post({
            "base_text": body.text,
            "media": [m.model_dump() for m in body.media],
            "thread": body.thread,
            "status": post_status,
            "created_by": p.actor,
        }, rows)

    @app.get("/posts")
    def list_posts(limit: int = 50, p: Principal = Depends(principal)):
        return store.list_posts(limit)

    @app.get("/posts/{post_id}")
    def get_post(post_id: str, p: Principal = Depends(principal)):
        post = store.get_post(post_id)
        if not post:
            raise HTTPException(404, "no such post")
        return {**post, "targets": store.list_targets(post_id)}

    @app.post("/posts/{post_id}/approve")
    def approve(post_id: str, p: Principal = Depends(principal)):
        owner_only(p)  # agents never approve their own drafts
        if not store.get_post(post_id):
            raise HTTPException(404, "no such post")
        for t in store.list_targets(post_id):
            if t["status"] == "draft":
                store.update_target(t["id"], {"status": "scheduled"})
        return store.update_post(post_id, {"status": "scheduled"})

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


def _default_app() -> FastAPI:
    load_dotenv()
    settings = Settings.from_env()
    if settings.supabase_url and settings.supabase_service_key:
        store: Store = SupabaseStore(settings.supabase_url, settings.supabase_service_key)
    else:
        store = MemoryStore(settings.platform_defaults)
        if not settings.token_key:
            # Local trial only: nothing is stored, so a throwaway key is fine.
            settings = Settings(**{**settings.__dict__, "token_key": TokenCipher.generate_key()})
    return create_app(settings, store, notifier_from_settings(settings))


def __getattr__(name: str):  # lazy so tests can import the module without env
    if name == "app":
        return _default_app()
    raise AttributeError(name)
