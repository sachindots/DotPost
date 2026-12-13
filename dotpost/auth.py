"""Who is calling: SacD (Supabase sign-in, allowlisted email) or an agent (API key)."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Header, HTTPException

from .config import Settings

AGENT_NAMES = {"claude_code", "builtin_agent"}


@dataclass(frozen=True)
class Principal:
    kind: str  # "owner" or "agent"
    name: str  # email for the owner, agent name for agents

    @property
    def is_owner(self) -> bool:
        return self.kind == "owner"

    @property
    def actor(self) -> str:
        return "owner" if self.is_owner else self.name


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{url}/auth/v1/.well-known/jwks.json")


def verify_supabase_jwt(token: str, settings: Settings) -> dict:
    opts = {"audience": "authenticated"}
    if settings.supabase_jwt_secret:
        return jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], **opts)
    if not settings.supabase_url:
        raise jwt.InvalidTokenError("no way to verify tokens: set SUPABASE_URL")
    key = _jwks_client(settings.supabase_url).get_signing_key_from_jwt(token)
    return jwt.decode(token, key.key, algorithms=["ES256", "RS256"], **opts)


def make_principal_dependency(settings: Settings):
    def principal(
        authorization: str | None = Header(default=None),
        x_api_key: str | None = Header(default=None),
        x_agent: str | None = Header(default=None),
    ) -> Principal:
        if x_api_key:
            if settings.agent_api_key and hmac.compare_digest(x_api_key, settings.agent_api_key):
                name = x_agent if x_agent in AGENT_NAMES else "claude_code"
                return Principal("agent", name)
            raise HTTPException(401, "bad API key")
        if authorization and authorization.lower().startswith("bearer "):
            try:
                claims = verify_supabase_jwt(authorization[7:], settings)
            except jwt.PyJWTError as exc:
                raise HTTPException(401, f"invalid sign-in token: {exc}") from exc
            email = (claims.get("email") or "").lower()
            if email and email in settings.owner_emails:
                return Principal("owner", email)
            raise HTTPException(403, "this account is not allowed to use DotPost")
        raise HTTPException(401, "sign in or send X-API-Key")

    return principal
