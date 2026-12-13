"""Alerts to SacD's Telegram chat. Approve/reject buttons come in phase 1."""

from __future__ import annotations

import httpx


class Notifier:
    def send(self, text: str) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class NullNotifier(Notifier):
    def __init__(self):
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)


class TelegramNotifier(Notifier):
    def __init__(self, bot_token: str, chat_id: str, client: httpx.Client | None = None):
        self.url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self.chat_id = chat_id
        self.client = client or httpx.Client(timeout=15.0)

    def send(self, text: str) -> None:
        resp = self.client.post(self.url, json={
            "chat_id": self.chat_id, "text": text[:4000], "disable_web_page_preview": True})
        resp.raise_for_status()


def notifier_from_settings(settings) -> Notifier:
    if settings.telegram_bot_token and settings.telegram_chat_id:
        return TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
    return NullNotifier()
