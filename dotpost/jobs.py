"""Run DotPost's scheduled jobs from the command line.

    python -m dotpost.jobs publish-due

This is what the free GitHub Actions schedule runs every few minutes. It talks
to Supabase directly, so no always-on API server is needed for posting. Each
run also counts as activity, which keeps a free Supabase project from pausing.
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import Settings, load_dotenv
from .crypto import TokenCipher
from .notify import notifier_from_settings
from .publisher import publish_due
from .store import SupabaseStore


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


def run_publish_due(settings: Settings) -> list[dict]:
    store = SupabaseStore(settings.supabase_url, settings.supabase_service_key)
    return publish_due(store, TokenCipher(settings.token_key), notifier_from_settings(settings))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m dotpost.jobs")
    parser.add_argument("job", choices=["publish-due"])
    args = parser.parse_args(argv)
    settings = _settings()
    if args.job == "publish-due":
        outcomes = run_publish_due(settings)
        print(json.dumps({"job": "publish-due", "handled": len(outcomes), "outcomes": outcomes}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
