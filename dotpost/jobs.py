"""Run DotPost's scheduled jobs from the command line.

    python -m dotpost.jobs frequent      # every 10 minutes
    python -m dotpost.jobs daily         # once a day
    python -m dotpost.jobs publish-due   # posting only

The free GitHub Actions schedules run these. They talk to Supabase directly, so
no always-on server is needed. Each run also counts as activity, which keeps a
free Supabase project from pausing.

frequent: publish due posts, handle Telegram presses and commands, send replies
          SacD approved, schedule reposts SacD approved.
daily:    pull stats, learn best times, fetch new comments, run the built-in
          agent, suggest reposts on Mondays, warn about sign-ins running out.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from typing import Any, Callable

from .config import Settings, load_dotenv
from .crypto import TokenCipher
from .notify import Notifier, notifier_from_settings
from .publisher import publish_due
from .store import Store, SupabaseStore, parse_dt, utcnow

TOKEN_WARN = timedelta(days=7)


def _settings() -> Settings:
    load_dotenv()
    settings = Settings.from_env()
    missing = [
        name
        for name, value in (
            ("SUPABASE_URL", settings.supabase_url),
            ("SUPABASE_SERVICE_KEY", settings.supabase_service_key),
            ("TOKEN_KEY", settings.token_key),
        )
        if not value
    ]
    if missing:
        raise SystemExit("Missing settings: " + ", ".join(missing))
    return settings


def _step(out: dict[str, Any], name: str, fn: Callable[[], Any]) -> None:
    """Run one step; a failure is reported but never stops the other steps."""
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def run_publish_due(settings: Settings) -> list[dict]:
    store = SupabaseStore(settings.supabase_url, settings.supabase_service_key)
    return publish_due(store, TokenCipher(settings.token_key), notifier_from_settings(settings))


def frequent(settings: Settings, store: Store, notifier: Notifier) -> dict[str, Any]:
    from .engagement import schedule_approved_reposts, send_approved_replies
    from .telegram_bot import bot_from_settings

    cipher = TokenCipher(settings.token_key)
    out: dict[str, Any] = {}
    bot = bot_from_settings(store, settings)
    if bot:  # read presses first, so an Approve lands in this same run
        _step(out, "telegram", bot.poll_once)
    _step(out, "reposts", lambda: schedule_approved_reposts(store))
    _step(out, "published", lambda: len(publish_due(store, cipher, notifier)))
    if not store.get_settings().get("paused"):
        _step(out, "replies_sent", lambda: send_approved_replies(store, cipher, notifier))
    return out


def token_warnings(store: Store, notifier: Notifier) -> list[str]:
    soon = utcnow() + TOKEN_WARN
    warned = []
    for a in store.list_accounts():
        exp = parse_dt(a.get("token_expires_at"))
        if a.get("enabled", True) and exp and exp < soon:
            warned.append(a["id"])
            days = max(0, (exp - utcnow()).days)
            notifier.send(f"DotPost: the {a['platform']} sign-in for {a.get('handle')} runs out in {days} day(s). "
                          f"Run scripts/{a['platform']}_auth.py on your laptop to renew it.")
    return warned


def daily(settings: Settings, store: Store, notifier: Notifier) -> dict[str, Any]:
    from .agent.daily import run_daily
    from .agent.provider import provider_from_settings
    from .analytics import pull_stats
    from .api import create_app
    from .client import DotPostClient
    from .engagement import suggest_reposts, sync_comments
    from .scheduling import compute_best_times

    cipher = TokenCipher(settings.token_key)
    out: dict[str, Any] = {}
    _step(out, "stats", lambda: pull_stats(store, cipher))
    _step(out, "best_times", lambda: {p: len(v) for p, v in compute_best_times(store).items()})
    _step(out, "comments", lambda: sync_comments(store, cipher))
    if settings.agent_api_key:
        provider = provider_from_settings(settings)
        app = create_app(settings, store, notifier, provider)
        client = DotPostClient.in_process(app, settings.agent_api_key, "builtin_agent")
        _step(out, "agent", lambda: run_daily(store, client, provider))
    if utcnow().weekday() == 0:
        _step(out, "reposts", lambda: len(suggest_reposts(store, notifier)))
    _step(out, "token_warnings", lambda: len(token_warnings(store, notifier)))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m dotpost.jobs")
    parser.add_argument("job", choices=["publish-due", "frequent", "daily"])
    args = parser.parse_args(argv)
    settings = _settings()
    if args.job == "publish-due":
        outcomes = run_publish_due(settings)
        print(json.dumps({"job": "publish-due", "handled": len(outcomes), "outcomes": outcomes}, default=str))
        return 0
    store = SupabaseStore(settings.supabase_url, settings.supabase_service_key)
    notifier = notifier_from_settings(settings)
    result = frequent(settings, store, notifier) if args.job == "frequent" else daily(settings, store, notifier)
    print(json.dumps({"job": args.job, **result}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
