"""The Telegram bot acts only for SacD's chat and uses the same approval rules."""

from datetime import datetime, timedelta, timezone

from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore
from dotpost.telegram_bot import TelegramBot


class FakeTelegram(NullNotifier):
    chat_id = "42"

    def __init__(self, updates=None):
        super().__init__()
        self.updates = updates or []
        self.calls = []

    def call(self, method, payload):
        self.calls.append((method, payload))
        if method == "getUpdates":
            return [u for u in self.updates if u["update_id"] >= payload["offset"]]
        return {}


def store_with_draft():
    store = MemoryStore({"x": True})
    acc = store.create_account({"platform": "x", "handle": "me", "credentials_encrypted": "x",
                                "agent_power": "drafts", "enabled": True})
    when = datetime.now(timezone.utc) + timedelta(days=1)
    post = store.create_post({"base_text": "hi", "status": "draft", "media": [], "thread": []},
                             [{"account_id": acc["id"], "scheduled_at": when, "next_attempt_at": when,
                               "status": "draft", "options": {}}])
    store.insert("approvals", {"kind": "post", "item_id": post["id"], "summary": "New post", "decision": None,
                               "telegram_message_id": 7})
    return store, post


def press(data, chat="42", uid=1):
    return {"update_id": uid, "callback_query": {"id": "q", "data": data, "message": {"chat": {"id": chat}}}}


def say(text, chat="42", uid=1):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "text": text}}


def test_approve_button_from_owner_schedules():
    store, post = store_with_draft()
    tg = FakeTelegram()
    bot = TelegramBot(store, tg)
    assert bot.handle_update(press(f"ap:p:{post['id']}")) == "Approved"
    assert store.list_targets(post["id"])[0]["status"] == "scheduled"
    assert ("answerCallbackQuery", {"callback_query_id": "q", "text": "Approved"}) in tg.calls
    assert tg.edits[0][0] == 7


def test_other_chats_are_ignored():
    store, post = store_with_draft()
    bot = TelegramBot(store, FakeTelegram())
    assert bot.handle_update(press(f"ap:p:{post['id']}", chat="999")) is None
    assert bot.handle_update(say("/resume", chat="999")) is None
    assert store.list_targets(post["id"])[0]["status"] == "draft"


def test_reject_cancels_draft():
    store, post = store_with_draft()
    TelegramBot(store, FakeTelegram()).handle_update(press(f"rj:p:{post['id']}"))
    assert store.list_targets(post["id"])[0]["status"] == "cancelled"
    assert store.get_post(post["id"])["status"] == "cancelled"


def test_pause_resume_status_queue_commands():
    store, post = store_with_draft()
    tg = FakeTelegram()
    bot = TelegramBot(store, tg)
    bot.handle_update(say("/pause"))
    assert store.get_settings()["paused"] is True
    assert "PAUSED" in bot.handle_update(say("/status"))
    bot.handle_update(say("/resume@DotPostBot"))
    assert store.get_settings()["paused"] is False
    assert "(draft)" in bot.handle_update(say("/queue"))
    assert "New post" in bot.handle_update(say("/approvals"))
    assert "/pause" in bot.handle_update(say("/help"))
    assert bot.handle_update(say("hello")) is None


def test_retry_and_cancel_buttons():
    store, post = store_with_draft()
    tid = store.list_targets(post["id"])[0]["id"]
    store.update_target(tid, {"status": "failed", "last_error": "boom"})
    bot = TelegramBot(store, FakeTelegram())
    assert bot.handle_update(press(f"retry:{tid}")).startswith("Trying again")
    assert store.list_targets(post["id"])[0]["status"] == "scheduled"
    assert bot.handle_update(press(f"cancel:{tid}")) == "Cancelled"
    store.update_target(tid, {"status": "posted"})
    assert bot.handle_update(press(f"cancel:{tid}")) == "It already went out"
    assert bot.handle_update(press("rm:-rf")) == "I don't know that button"


def test_poll_once_moves_offset():
    store, post = store_with_draft()
    tg = FakeTelegram([say("/pause", uid=5), press(f"ap:p:{post['id']}", uid=6)])
    bot = TelegramBot(store, tg)
    assert bot.poll_once() == 2
    assert store.get_settings()["telegram_offset"] == 7
    assert bot.poll_once() == 0


def test_old_button_after_a_decision_changes_nothing():
    store, post = store_with_draft()
    bot = TelegramBot(store, FakeTelegram())
    bot.handle_update(press(f"ap:p:{post['id']}"))
    assert bot.handle_update(press(f"rj:p:{post['id']}")) == "already decided"
    assert store.list_targets(post["id"])[0]["status"] == "scheduled"
    c = store.insert("comments", {"target_id": "t", "platform_comment_id": "1", "reply_status": "sent"})[0]
    assert bot.handle_update(press(f"rj:c:{c['id']}")) == "already decided"
    assert store.select("comments")[0]["reply_status"] == "sent"
