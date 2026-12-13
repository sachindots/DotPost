"""Storage: an in-memory store for tests and scripts, and a Supabase store.

The Supabase store talks to PostgREST with the service key, which bypasses
row-level security. Only the backend holds that key; the dashboard uses the
owner's own sign-in and is limited by the policies in the migrations.
"""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def parse_dt(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class Store(Protocol):
    def get_settings(self) -> dict[str, Any]: ...
    def update_settings(self, fields: dict[str, Any]) -> dict[str, Any]: ...
    def list_accounts(self) -> list[dict[str, Any]]: ...
    def get_account(self, account_id: str) -> dict[str, Any] | None: ...
    def create_account(self, row: dict[str, Any]) -> dict[str, Any]: ...
    def update_account(self, account_id: str, fields: dict[str, Any]) -> dict[str, Any]: ...
    def create_post(self, post: dict[str, Any], targets: list[dict[str, Any]]) -> dict[str, Any]: ...
    def get_post(self, post_id: str) -> dict[str, Any] | None: ...
    def list_posts(self, limit: int = 50) -> list[dict[str, Any]]: ...
    def update_post(self, post_id: str, fields: dict[str, Any]) -> dict[str, Any]: ...
    def list_targets(self, post_id: str) -> list[dict[str, Any]]: ...
    def due_targets(self, now: datetime) -> list[dict[str, Any]]: ...
    def claim_target(self, target_id: str) -> bool: ...
    def update_target(self, target_id: str, fields: dict[str, Any]) -> dict[str, Any]: ...
    def list_failures(self) -> list[dict[str, Any]]: ...


DEFAULT_SETTINGS = {
    "id": 1,
    "paused": False,
    "platform_enabled": {"youtube": True, "instagram": True, "x": False, "linkedin": False},
    "fallback_time": "19:30",
    "timezone": "Asia/Kolkata",
    "x_monthly_limit_usd": 5.0,
    "x_spend_month_usd": 0.0,
}

ACCOUNT_PUBLIC_FIELDS = (
    "id", "platform", "handle", "external_id", "display_name",
    "enabled", "agent_power", "token_expires_at", "created_at",
)


def public_account(row: dict[str, Any]) -> dict[str, Any]:
    """Account without its encrypted credentials, safe to return from the API."""
    return {k: row.get(k) for k in ACCOUNT_PUBLIC_FIELDS}


class MemoryStore:
    def __init__(self, platform_defaults: dict[str, bool] | None = None):
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        if platform_defaults:
            self.settings["platform_enabled"].update(platform_defaults)
        self.accounts: dict[str, dict[str, Any]] = {}
        self.posts: dict[str, dict[str, Any]] = {}
        self.targets: dict[str, dict[str, Any]] = {}

    def get_settings(self):
        return copy.deepcopy(self.settings)

    def update_settings(self, fields):
        self.settings.update(fields)
        return self.get_settings()

    def list_accounts(self):
        return [dict(a) for a in self.accounts.values()]

    def get_account(self, account_id):
        a = self.accounts.get(account_id)
        return dict(a) if a else None

    def create_account(self, row):
        row = {"id": str(uuid.uuid4()), "enabled": True, "agent_power": "drafts",
               "created_at": utcnow(), **row}
        self.accounts[row["id"]] = row
        return dict(row)

    def update_account(self, account_id, fields):
        self.accounts[account_id].update(fields)
        return dict(self.accounts[account_id])

    def create_post(self, post, targets):
        post = {"id": str(uuid.uuid4()), "created_at": utcnow(), **post}
        self.posts[post["id"]] = post
        for t in targets:
            t = {"id": str(uuid.uuid4()), "retry_count": 0, "created_at": utcnow(), **t,
                 "post_id": post["id"]}
            self.targets[t["id"]] = t
        return {**post, "targets": self.list_targets(post["id"])}

    def get_post(self, post_id):
        p = self.posts.get(post_id)
        return dict(p) if p else None

    def list_posts(self, limit=50):
        rows = sorted(self.posts.values(), key=lambda p: p["created_at"], reverse=True)[:limit]
        return [{**p, "targets": self.list_targets(p["id"])} for p in rows]

    def update_post(self, post_id, fields):
        self.posts[post_id].update(fields)
        return dict(self.posts[post_id])

    def list_targets(self, post_id):
        return [dict(t) for t in self.targets.values() if t["post_id"] == post_id]

    def due_targets(self, now):
        return [
            dict(t) for t in self.targets.values()
            if t["status"] == "scheduled" and parse_dt(t.get("next_attempt_at")) <= now
        ]

    def claim_target(self, target_id):
        t = self.targets[target_id]
        if t["status"] != "scheduled":
            return False
        t["status"] = "posting"
        return True

    def update_target(self, target_id, fields):
        self.targets[target_id].update(fields)
        return dict(self.targets[target_id])

    def list_failures(self):
        return [dict(t) for t in self.targets.values() if t["status"] in ("failed", "held")]


class SupabaseStore:
    def __init__(self, url: str, service_key: str, client: httpx.Client | None = None):
        if not url or not service_key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_KEY are required")
        self.rest = f"{url.rstrip('/')}/rest/v1"
        self.client = client or httpx.Client(timeout=30.0)
        self.headers = {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _req(self, method: str, table: str, *, params=None, json=None) -> list[dict[str, Any]]:
        body = None
        if json is not None:
            body = [{k: _iso(v) for k, v in r.items()} for r in json] if isinstance(json, list) \
                else {k: _iso(v) for k, v in json.items()}
        resp = self.client.request(method, f"{self.rest}/{table}", params=params, json=body,
                                   headers=self.headers)
        if not resp.is_success:
            raise RuntimeError(f"Supabase {method} {table} failed {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else []

    def get_settings(self):
        rows = self._req("GET", "settings", params={"id": "eq.1", "select": "*"})
        return rows[0] if rows else copy.deepcopy(DEFAULT_SETTINGS)

    def update_settings(self, fields):
        return self._req("PATCH", "settings", params={"id": "eq.1"}, json=fields)[0]

    def list_accounts(self):
        return self._req("GET", "accounts", params={"select": "*", "order": "created_at"})

    def get_account(self, account_id):
        rows = self._req("GET", "accounts", params={"id": f"eq.{account_id}", "select": "*"})
        return rows[0] if rows else None

    def create_account(self, row):
        return self._req("POST", "accounts", json=row)[0]

    def update_account(self, account_id, fields):
        return self._req("PATCH", "accounts", params={"id": f"eq.{account_id}"}, json=fields)[0]

    def create_post(self, post, targets):
        created = self._req("POST", "posts", json=post)[0]
        rows = [{**t, "post_id": created["id"]} for t in targets]
        created["targets"] = self._req("POST", "post_targets", json=rows) if rows else []
        return created

    def get_post(self, post_id):
        rows = self._req("GET", "posts", params={"id": f"eq.{post_id}", "select": "*"})
        return rows[0] if rows else None

    def list_posts(self, limit=50):
        return self._req("GET", "posts", params={
            "select": "*,targets:post_targets(*)", "order": "created_at.desc", "limit": str(limit)})

    def update_post(self, post_id, fields):
        return self._req("PATCH", "posts", params={"id": f"eq.{post_id}"}, json=fields)[0]

    def list_targets(self, post_id):
        return self._req("GET", "post_targets", params={"post_id": f"eq.{post_id}", "select": "*"})

    def due_targets(self, now):
        return self._req("GET", "post_targets", params={
            "status": "eq.scheduled", "next_attempt_at": f"lte.{now.isoformat()}",
            "select": "*", "order": "next_attempt_at", "limit": "50"})

    def claim_target(self, target_id):
        # Conditional update: only one worker can move a row from scheduled to posting.
        rows = self._req("PATCH", "post_targets",
                         params={"id": f"eq.{target_id}", "status": "eq.scheduled"},
                         json={"status": "posting"})
        return bool(rows)

    def update_target(self, target_id, fields):
        return self._req("PATCH", "post_targets", params={"id": f"eq.{target_id}"}, json=fields)[0]

    def list_failures(self):
        return self._req("GET", "post_targets", params={
            "status": "in.(failed,held)", "select": "*", "order": "updated_at.desc", "limit": "50"})
