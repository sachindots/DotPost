"""SacD's Telegram bot: approve or reject drafts, pause and resume, see the queue.

Only messages from SacD's own chat (TELEGRAM_CHAT_ID) are acted on; everything
else is ignored. The bot never posts by itself: Approve hands the item to the
normal schedule, which the posting job picks up.

Updates are read with getUpdates (no public webhook needed):
- the 10-minute job calls poll_once(), so presses are handled within minutes;
- on the laptop, `python -m dotpost.telegram_bot` answers within seconds.
"""

from __future__ import annotations

import sys
import time
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from . import activity
from .adapters import platform_enabled
from .approvals import KINDS, DecisionError, decide
from .notify import TelegramNotifier
from .store import Store, parse_dt, utcnow

HELP = (
    "DotPost commands:\n"
    "/status - is posting on, what waits on you\n"
    "/queue - the next posts\n"
    "/failures - posts that didn't go out\n"
    "/approvals - what waits for your yes\n"
    "/pause - stop all posting now\n"
    "/resume - start posting again\n"
    "Buttons under a message approve, reject, retry or cancel."
)


class TelegramBot:
    def __init__(self, store: Store, notifier: TelegramNotifier):
        self.store = store
        self.tg = notifier
        self.chat_id = str(notifier.chat_id)

    # ---- entry points -------------------------------------------------------
    def poll_once(self, timeout: int = 0) -> int:
        """Read new updates once and handle them. Returns how many were handled."""
        offset = int(self.store.get_settings().get("telegram_offset") or 0)
        updates = self.tg.call("getUpdates", {"offset": offset, "timeout": timeout,
                                              "allowed_updates": ["message", "callback_query"]})
        if not isinstance(updates, list):
            updates = []
        for u in updates:
            try:
                self.handle_update(u)
            finally:
                offset = max(offset, int(u["update_id"]) + 1)
                self.store.update_settings({"telegram_offset": offset})
        return len(updates)

    def run_forever(self) -> None:  # pragma: no cover - laptop loop
        while True:
            try:
                self.poll_once(timeout=50)
            except httpx.HTTPError as exc:
                print(f"telegram: {exc}", file=sys.stderr)
                time.sleep(10)

    # ---- handling -------------------------------------------------------------
    def _from_owner(self, chat: dict[str, Any] | None) -> bool:
        return bool(chat) and str(chat.get("id")) == self.chat_id

    def handle_update(self, u: dict[str, Any]) -> str | None:
        if "callback_query" in u:
            q = u["callback_query"]
            chat = (q.get("message") or {}).get("chat")
            if not self._from_owner(chat):
                return None
            answer = self.on_button(q.get("data") or "")
            try:
                self.tg.call("answerCallbackQuery", {"callback_query_id": q["id"], "text": answer[:190]})
            except httpx.HTTPError:
                pass
            return answer
        msg = u.get("message") or {}
        if not self._from_owner(msg.get("chat")):
            return None
        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            return None
        reply = self.on_command(text.split()[0].split("@")[0].lower())
        self.tg.send(reply)
        return reply

    def on_button(self, data: str) -> str:
        parts = data.split(":")
        try:
            if parts[0] in ("ap", "rj") and len(parts) == 3 and parts[1] in KINDS:
                decide(self.store, self.tg, KINDS[parts[1]], parts[2], parts[0] == "ap")
                return "Approved" if parts[0] == "ap" else "Rejected"
            if parts[0] == "retry" and len(parts) == 2:
                return self._retry(parts[1])
            if parts[0] == "cancel" and len(parts) == 2:
                return self._cancel(parts[1])
        except DecisionError as exc:
            return str(exc)
        return "I don't know that button"

    def on_command(self, cmd: str) -> str:
        if cmd == "/pause":
            self.store.update_settings({"paused": True})
            activity.log(self.store, "owner", "pause", via="telegram")
            return "Paused. Nothing will post until you send /resume."
        if cmd == "/resume":
            self.store.update_settings({"paused": False})
            activity.log(self.store, "owner", "resume", via="telegram")
            return "Posting is on again."
        if cmd == "/status":
            return self.status_text()
        if cmd == "/queue":
            return self.queue_text()
        if cmd == "/failures":
            return self.failures_text()
        if cmd == "/approvals":
            rows = self.store.select("approvals", {"decision": "is.null"}, order="created_at.asc")
            if not rows:
                return "Nothing waits for your yes."
            return "Waiting for your yes:\n" + "\n".join(
                f"- {(r.get('summary') or r['kind']).splitlines()[0][:120]}" for r in rows[:10])
        return HELP

    # ---- buttons ----------------------------------------------------------------
    def _target(self, target_id: str) -> dict[str, Any] | None:
        rows = self.store.select("post_targets", {"id": f"eq.{target_id}"})
        return rows[0] if rows else None

    def _retry(self, target_id: str) -> str:
        t = self._target(target_id)
        if not t:
            return "That post is gone"
        if t["status"] not in ("failed", "held"):
            return f"That post is {t['status']} now"
        account = self.store.get_account(t["account_id"]) or {}
        switches = self.store.get_settings().get("platform_enabled") or {}
        if not (platform_enabled(switches, account.get("platform", "x")) and account.get("enabled", True)):
            return f"{account.get('platform')} is switched off"
        self.store.update_target(target_id, {"status": "scheduled", "retry_count": 0,
                                             "next_attempt_at": utcnow(), "last_error": None})
        activity.log(self.store, "owner", "retry", "target", target_id)
        return "Trying again in the next run"

    def _cancel(self, target_id: str) -> str:
        t = self._target(target_id)
        if not t:
            return "That post is gone"
        if t["status"] in ("posted", "posting"):
            return "It already went out"
        if t.get("platform_post_id"):
            self.store.update_target(target_id, {"status": "scheduled", "next_attempt_at": utcnow(),
                                                 "options": {**(t.get("options") or {}), "cancel": True}})
        else:
            self.store.update_target(target_id, {"status": "cancelled"})
        activity.log(self.store, "owner", "cancel", "target", target_id)
        return "Cancelled"

    # ---- texts ---------------------------------------------------------------------
    def _zone(self) -> ZoneInfo:
        return ZoneInfo(self.store.get_settings().get("timezone") or "Asia/Kolkata")

    def status_text(self) -> str:
        s = self.store.get_settings()
        switches = s.get("platform_enabled") or {}
        on = [p for p, v in switches.items() if v]
        waiting = len(self.store.select("approvals", {"decision": "is.null"}))
        failed = len(self.store.list_failures())
        return "\n".join([
            "Posting is PAUSED." if s.get("paused") else "Posting is on.",
            f"Platforms on: {', '.join(on) or 'none'}",
            f"Waiting for your yes: {waiting}",
            f"Didn't go out: {failed}",
            f"X spend this month: ${float(s.get('x_spend_month_usd') or 0):.2f} of "
            f"${float(s.get('x_monthly_limit_usd') or 0):.2f}",
        ])

    def queue_text(self, limit: int = 10) -> str:
        now = utcnow()
        rows = self.store.select("post_targets", {"status": "in.(scheduled,platform_scheduled,held,draft)",
                                                  "scheduled_at": f"gte.{(now - timedelta(hours=1)).isoformat()}"},
                                 order="scheduled_at.asc", limit=limit)
        if not rows:
            return "Nothing is scheduled."
        accounts = {a["id"]: a for a in self.store.list_accounts()}
        zone = self._zone()
        lines = []
        for t in rows:
            a = accounts.get(t["account_id"], {})
            post = self.store.get_post(t["post_id"]) or {}
            when = parse_dt(t["scheduled_at"]).astimezone(zone).strftime("%a %d %b %I:%M %p")
            text = (t.get("text_override") or post.get("base_text") or "").replace("\n", " ")[:60]
            tag = "" if t["status"] in ("scheduled", "platform_scheduled") else f" ({t['status']})"
            lines.append(f"- {when}, {a.get('platform')}{tag}: {text}")
        return "Next posts:\n" + "\n".join(lines)

    def failures_text(self) -> str:
        rows = self.store.list_failures()
        if not rows:
            return "Nothing failed."
        return "Didn't go out:\n" + "\n".join(
            f"- {str(t.get('last_error') or 'unknown error')[:120]}" for t in rows[:10])


def bot_from_settings(store: Store, settings) -> TelegramBot | None:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return None
    return TelegramBot(store, TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id))


def main() -> int:  # pragma: no cover - laptop entry point
    from .api import store_from_settings
    from .config import Settings, load_dotenv

    load_dotenv()
    settings = Settings.from_env()
    bot = bot_from_settings(store_from_settings(settings), settings)
    if not bot:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID first (scripts/telegram_setup.py).")
    print("DotPost Telegram bot is listening. Ctrl+C to stop.")
    bot.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
