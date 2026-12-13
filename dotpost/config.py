"""Settings read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(v.strip().lower() for v in value.split(",") if v.strip())


def load_dotenv(path: str | None = None) -> None:
    """Load KEY=VALUE lines into os.environ without overwriting what is set.

    The file is DOTPOST_ENV_FILE if set, otherwise .env in the current folder.
    """
    path = path or os.environ.get("DOTPOST_ENV_FILE") or ".env"
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_jwt_secret: str = ""
    owner_emails: tuple[str, ...] = ()
    token_key: str = ""
    agent_api_key: str = ""
    job_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_graph_version: str = "v23.0"
    x_client_id: str = ""
    x_client_secret: str = ""
    x_monthly_limit_usd: float = 5.0
    timezone: str = "Asia/Kolkata"
    # built-in agent's model: any OpenAI-compatible chat API (Groq's free open models by default)
    model_api_key: str = ""
    model_base_url: str = "https://api.groq.com/openai/v1"
    model_name: str = "openai/gpt-oss-20b"
    link_base: str = ""  # where short links open, e.g. https://sachindots.github.io/DotPost/l/#
    dashboard_url: str = ""
    media_folder: str = ""  # laptop folder the helper watches
    drive_folder_id: str = ""  # Drive folder the helper uploads to
    platform_defaults: dict[str, bool] = field(
        default_factory=lambda: {"youtube": True, "instagram": True, "x": False, "linkedin": False}
    )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        return cls(
            supabase_url=e.get("SUPABASE_URL", "").rstrip("/"),
            supabase_service_key=e.get("SUPABASE_SERVICE_KEY", ""),
            supabase_jwt_secret=e.get("SUPABASE_JWT_SECRET", ""),
            owner_emails=_list(e.get("OWNER_EMAILS")),
            token_key=e.get("TOKEN_KEY", ""),
            agent_api_key=e.get("AGENT_API_KEY", ""),
            job_secret=e.get("JOB_SECRET", ""),
            telegram_bot_token=e.get("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=e.get("TELEGRAM_CHAT_ID", ""),
            google_client_id=e.get("GOOGLE_CLIENT_ID", ""),
            google_client_secret=e.get("GOOGLE_CLIENT_SECRET", ""),
            meta_app_id=e.get("META_APP_ID", ""),
            meta_app_secret=e.get("META_APP_SECRET", ""),
            meta_graph_version=e.get("META_GRAPH_VERSION", "v23.0") or "v23.0",
            x_client_id=e.get("X_CLIENT_ID", ""),
            x_client_secret=e.get("X_CLIENT_SECRET", ""),
            x_monthly_limit_usd=float(e.get("X_MONTHLY_LIMIT_USD", "5") or 5),
            timezone=e.get("DOTPOST_TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata",
            platform_defaults={
                "youtube": _bool(e.get("PLATFORM_YOUTUBE"), True),
                "instagram": _bool(e.get("PLATFORM_INSTAGRAM"), True),
                # X stays off unless switched on on purpose: every post costs money.
                "x": _bool(e.get("PLATFORM_X"), False),
                "linkedin": _bool(e.get("PLATFORM_LINKEDIN"), False),
            },
            model_api_key=e.get("MODEL_API_KEY", ""),
            model_base_url=e.get("MODEL_BASE_URL", "https://api.groq.com/openai/v1") or "https://api.groq.com/openai/v1",
            model_name=e.get("MODEL_NAME", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
            link_base=e.get("DOTPOST_LINK_BASE", "").rstrip("/"),
            dashboard_url=e.get("DOTPOST_DASHBOARD_URL", "").rstrip("/"),
            media_folder=e.get("DOTPOST_MEDIA_FOLDER", ""),
            drive_folder_id=e.get("DRIVE_FOLDER_ID", ""),
        )
