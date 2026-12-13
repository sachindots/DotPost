"""Messages to SacD's Telegram chat, with optional buttons.

Buttons are rows of (label, callback data). The bot in dotpost/telegram_bot.py
handles the presses.
"""

from __future__ import annotations

from typing import Sequence

import httpx

Buttons = Sequence[Sequence[tuple[str, str]]]


class Notifier:
    def send(self, text: str, buttons: Buttons | None = None) -> int | None:  # pragma: no cover
        raise NotImplementedError

    def edit(self, message_id: int, text: str) -> None:  # pragma: no cover
        pass


class NullNotifier(Notifier):
    def __init__(self):
        self.sent: list[str] = []
        self.buttons: list[Buttons | None] = []
        self.edits: list[tuple[int, str]] = []

    def send(self, text: str, buttons: Buttons | None = None) -> int | None:
        self.sent.append(text)
        self.buttons.append(buttons)
        return len(self.sent)

    def edit(self, message_id: int, text: str) -> None:
        self.edits.append((message_id, text))


def keyboard(buttons: Buttons) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": data[:64]} for label, data in row]
                                for row in buttons]}


class TelegramNotifier(Notifier):
    def __init__(self, bot_token: str, chat_id: str, client: httpx.Client | None = None):
        self.api = f"https://api.telegram.org/bot{bot_token}"
        self.chat_id = chat_id
        self.client = client or httpx.Client(timeout=15.0)

    def call(self, method: str, payload: dict) -> dict:
        resp = self.client.post(f"{self.api}/{method}", json=payload)
        resp.raise_for_status()
        return resp.json().get("result") or {}

    def send(self, text: str, buttons: Buttons | None = None) -> int | None:
        payload = {"chat_id": self.chat_id, "text": text[:4000], "disable_web_page_preview": True}
        if buttons:
            payload["reply_markup"] = keyboard(buttons)
        return self.call("sendMessage", payload).get("message_id")

    def edit(self, message_id: int, text: str) -> None:
        try:
            self.call("editMessageText", {"chat_id": self.chat_id, "message_id": message_id,
                                          "text": text[:4000], "disable_web_page_preview": True})
        except httpx.HTTPError:
            pass  # an old message may no longer be editable


def notifier_from_settings(settings) -> Notifier:
    if settings.telegram_bot_token and settings.telegram_chat_id:
        return TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
    return NullNotifier()
