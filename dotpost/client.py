"""A small client for the DotPost API, used by the MCP server and the built-in agent.

Two ways to reach DotPost:
- remote: DOTPOST_API_URL points at a running API (e.g. on the laptop);
- in-process (default): the API runs inside this process against Supabase, so
  Claude Code needs no server running. The same rules apply either way, because
  every call goes through the API with the agent key.
"""

from __future__ import annotations

from typing import Any

import httpx


class DotPostError(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(f"DotPost said {status}: {detail}")
        self.status = status
        self.detail = detail


class DotPostClient:
    def __init__(self, http: httpx.Client | Any, api_key: str, agent: str = "claude_code"):
        self.http = http
        self.headers = {"X-API-Key": api_key, "X-Agent": agent}

    @classmethod
    def remote(cls, base_url: str, api_key: str, agent: str = "claude_code") -> "DotPostClient":
        return cls(httpx.Client(base_url=base_url.rstrip("/"), timeout=120.0), api_key, agent)

    @classmethod
    def in_process(cls, app, api_key: str, agent: str = "claude_code") -> "DotPostClient":
        from fastapi.testclient import TestClient

        return cls(TestClient(app, base_url="http://dotpost.local"), api_key, agent)

    def call(self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        resp = self.http.request(method, path, json=json, params=params, headers=self.headers)
        try:
            body = resp.json()
        except ValueError:
            body = resp.text
        if resp.status_code >= 400:
            detail = body.get("detail", body) if isinstance(body, dict) else body
            raise DotPostError(resp.status_code, detail)
        return body

    def get(self, path: str, **params: Any) -> Any:
        return self.call("GET", path, params=params)

    def post(self, path: str, json: Any = None, **params: Any) -> Any:
        return self.call("POST", path, json=json if json is not None else {}, params=params)

    def patch(self, path: str, json: Any) -> Any:
        return self.call("PATCH", path, json=json)

    def put(self, path: str, json: Any) -> Any:
        return self.call("PUT", path, json=json)

    def delete(self, path: str) -> Any:
        return self.call("DELETE", path)


def client_from_env(agent: str = "claude_code") -> DotPostClient:
    import os

    from .config import Settings, load_dotenv

    load_dotenv()
    settings = Settings.from_env()
    if not settings.agent_api_key:
        raise SystemExit("Set AGENT_API_KEY (made by scripts/gen_keys.py) first.")
    url = os.environ.get("DOTPOST_API_URL", "").strip()
    if url:
        return DotPostClient.remote(url, settings.agent_api_key, agent)
    from .api import default_app

    return DotPostClient.in_process(default_app(), settings.agent_api_key, agent)
