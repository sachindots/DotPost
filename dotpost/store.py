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
    # generic table access, PostgREST-style filters ("eq.x", "in.(a,b)", "gte.2026-01-01", "is.null")
    def select(self, table: str, filters: dict[str, str] | None = None, *, order: str | None = None,
               limit: int | None = None) -> list[dict[str, Any]]: ...
    def insert(self, table: str, rows: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]: ...
    def upsert(self, table: str, rows: list[dict[str, Any]], on_conflict: str) -> list[dict[str, Any]]: ...
    def patch(self, table: str, filters: dict[str, str], fields: dict[str, Any]) -> list[dict[str, Any]]: ...
    def remove(self, table: str, filters: dict[str, str]) -> list[dict[str, Any]]: ...


DEFAULT_SETTINGS = {
    "id": 1,
    "paused": False,
    "platform_enabled": {"youtube": True, "instagram": True, "x": False, "linkedin": False},
    "fallback_time": "19:30",
    "timezone": "Asia/Kolkata",
    "x_monthly_limit_usd": 5.0,
    "x_spend_month_usd": 0.0,
    "telegram_offset": 0,
    "best_times": {},
    "agent_enabled": True,
}

# Primary keys of tables that do not use a generated "id" column.
TABLE_KEYS = {
    "connections": ("name",),
    "post_stats": ("target_id", "captured_on"),
    "account_stats": ("account_id", "captured_on"),
    "short_links": ("code",),
    "youtube_meta": ("target_id",),
    "allowed_users": ("email",),
}
IDENTITY_TABLES = {"activity_log", "link_clicks"}


def _cmp_value(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _norm(v: Any) -> Any:
    """Compare stored values and filter strings the way PostgREST would (roughly)."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, datetime) or hasattr(v, "isoformat"):
        return _cmp_value(v)
    s = str(v)
    try:
        return float(s)
    except ValueError:
        pass
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d.astimezone(timezone.utc).isoformat() if d.tzinfo else d.isoformat()
    except ValueError:
        return s


def matches(row: dict[str, Any], filters: dict[str, str] | None) -> bool:
    for col, expr in (filters or {}).items():
        op, _, arg = str(expr).partition(".")
        val = row.get(col)
        if op == "is":
            if arg == "null" and val is not None:
                return False
            if arg == "true" and val is not True:
                return False
            if arg == "false" and val is not False:
                return False
            continue
        if op == "in":
            options = [a.strip().strip('"') for a in arg.strip("()").split(",") if a.strip()]
            if str(val) not in options:
                return False
            continue
        if op == "eq" and str(_norm(val)) != str(_norm(arg)) and str(val) != arg:
            if not (isinstance(val, bool) and arg in ("true", "false") and val == (arg == "true")):
                return False
            continue
        if op == "neq" and (str(val) == arg or str(_norm(val)) == str(_norm(arg))):
            return False
        if op in ("gt", "gte", "lt", "lte"):
            if val is None:
                return False
            a, b = _norm(val), _norm(arg)
            try:
                ok = {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
            except TypeError:
                ok = {"gt": str(a) > str(b), "gte": str(a) >= str(b),
                      "lt": str(a) < str(b), "lte": str(a) <= str(b)}[op]
            if not ok:
                return False
        if op == "cs":  # array contains
            needle = arg.strip("{}")
            if needle not in (val or []):
                return False
    return True


def _sort(rows: list[dict[str, Any]], order: str | None) -> list[dict[str, Any]]:
    if not order:
        return rows
    for part in reversed(order.split(",")):
        col, _, direction = part.partition(".")
        rows = sorted(rows, key=lambda r: (r.get(col) is None, _norm(r.get(col)) if r.get(col) is not None else ""),
                      reverse=direction.startswith("desc"))
    return rows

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
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self._seq = 0

    # generic tables (everything except settings, accounts, posts, post_targets)
    def _table(self, table: str) -> list[dict[str, Any]]:
        if table == "accounts":
            return list(self.accounts.values())
        if table == "posts":
            return list(self.posts.values())
        if table == "post_targets":
            return list(self.targets.values())
        return self.tables.setdefault(table, [])

    def select(self, table, filters=None, *, order=None, limit=None):
        rows = [copy.deepcopy(r) for r in self._table(table) if matches(r, filters)]
        rows = _sort(rows, order)
        return rows[:limit] if limit else rows

    def _fill(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        if table in IDENTITY_TABLES:
            self._seq += 1
            row.setdefault("id", self._seq)
        elif table not in TABLE_KEYS:
            row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", utcnow())
        return row

    def insert(self, table, rows):
        rows = rows if isinstance(rows, list) else [rows]
        out = []
        for r in rows:
            r = self._fill(table, r)
            if table == "accounts":
                self.accounts[r["id"]] = {"enabled": True, "agent_power": "drafts", **r}
            elif table == "posts":
                self.posts[r["id"]] = r
            elif table == "post_targets":
                self.targets[r["id"]] = {"retry_count": 0, **r}
            else:
                self.tables.setdefault(table, []).append(r)
            out.append(copy.deepcopy(r))
        return out

    def upsert(self, table, rows, on_conflict):
        keys = [k.strip() for k in on_conflict.split(",")]
        out = []
        for r in rows:
            existing = [x for x in self._table(table) if all(str(x.get(k)) == str(r.get(k)) for k in keys)]
            if existing:
                existing[0].update(r)
                out.append(copy.deepcopy(existing[0]))
            else:
                out.extend(self.insert(table, r))
        return out

    def patch(self, table, filters, fields):
        out = []
        for r in self._table(table):
            if matches(r, filters):
                r.update(fields)
                r["updated_at"] = utcnow()
                out.append(copy.deepcopy(r))
        return out

    def remove(self, table, filters):
        if table in ("accounts", "posts", "post_targets"):
            store = {"accounts": self.accounts, "posts": self.posts, "post_targets": self.targets}[table]
            gone = [k for k, r in store.items() if matches(r, filters)]
            return [store.pop(k) for k in gone]
        keep, gone = [], []
        for r in self.tables.get(table, []):
            (gone if matches(r, filters) else keep).append(r)
        self.tables[table] = keep
        return gone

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
        self.targets[target_id]["updated_at"] = utcnow()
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

    def select(self, table, filters=None, *, order=None, limit=None):
        params = {"select": "*", **(filters or {})}
        if order:
            params["order"] = order
        if limit:
            params["limit"] = str(limit)
        return self._req("GET", table, params=params)

    def insert(self, table, rows):
        out = self._req("POST", table, json=rows if isinstance(rows, list) else rows)
        return out if isinstance(out, list) else [out]

    def upsert(self, table, rows, on_conflict):
        if not rows:
            return []
        headers = {**self.headers, "Prefer": "return=representation,resolution=merge-duplicates"}
        body = [{k: _iso(v) for k, v in r.items()} for r in rows]
        resp = self.client.post(f"{self.rest}/{table}", params={"on_conflict": on_conflict},
                                json=body, headers=headers)
        if not resp.is_success:
            raise RuntimeError(f"Supabase upsert {table} failed {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else []

    def patch(self, table, filters, fields):
        if not filters:
            raise ValueError("refusing to update a whole table")
        return self._req("PATCH", table, params=filters, json=fields)

    def remove(self, table, filters):
        if not filters:
            raise ValueError("refusing to delete a whole table")
        return self._req("DELETE", table, params=filters)
