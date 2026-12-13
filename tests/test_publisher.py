from datetime import datetime, timedelta, timezone

from dotpost.adapters import AdapterError, PostResult
from dotpost.adapters.base import Adapter, Platform
from dotpost.crypto import TokenCipher
from dotpost.notify import NullNotifier
from dotpost.publisher import publish_due
from dotpost.store import MemoryStore

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


class FakeAdapter(Adapter):
    platform = Platform.INSTAGRAM
    script: list = []

    def validate(self, req):
        return []

    def publish(self, req):
        step = FakeAdapter.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def get_stats(self, pid):
        raise NotImplementedError


def setup(platform="instagram"):
    store, cipher = MemoryStore(), TokenCipher(TokenCipher.generate_key())
    acc = store.create_account({"platform": platform, "handle": "@me",
                                "credentials_encrypted": cipher.encrypt({"access_token": "t"})})
    post = store.create_post({"base_text": "hi", "media": [], "status": "scheduled"}, [{
        "account_id": acc["id"], "scheduled_at": NOW, "next_attempt_at": NOW, "status": "scheduled",
        "options": {}}])
    return store, cipher, post["targets"][0]["id"]


def factory(platform, creds):
    return FakeAdapter(creds)


def test_success():
    store, cipher, tid = setup()
    FakeAdapter.script = [PostResult("M1", "https://ig/p/1", "posted")]
    publish_due(store, cipher, NullNotifier(), now=NOW, adapter_factory=factory)
    t = store.targets[tid]
    assert t["status"] == "posted" and t["platform_post_id"] == "M1"
    assert store.posts[t["post_id"]]["status"] == "posted"


def test_three_retries_then_alert():
    store, cipher, tid = setup()
    note = NullNotifier()
    FakeAdapter.script = [AdapterError("busy", retryable=True)] * 4
    now = NOW
    for _ in range(4):
        publish_due(store, cipher, note, now=now, adapter_factory=factory)
        now += timedelta(minutes=5)
    t = store.targets[tid]
    assert t["status"] == "failed" and t["retry_count"] == 3
    assert len(note.sent) == 1 and "after 3 retries" in note.sent[0]


def test_retry_waits_five_minutes():
    store, cipher, tid = setup()
    FakeAdapter.script = [AdapterError("busy", retryable=True)]
    publish_due(store, cipher, NullNotifier(), now=NOW, adapter_factory=factory)
    assert store.targets[tid]["next_attempt_at"] == NOW + timedelta(minutes=5)
    assert publish_due(store, cipher, NullNotifier(), now=NOW + timedelta(minutes=4),
                       adapter_factory=factory) == []


def test_switched_off_platform_is_held():
    store, cipher, tid = setup("x")  # X is off by default
    publish_due(store, cipher, NullNotifier(), now=NOW, adapter_factory=factory)
    assert store.targets[tid]["status"] == "held"


def test_pause_stops_everything():
    store, cipher, tid = setup()
    store.update_settings({"paused": True})
    assert publish_due(store, cipher, NullNotifier(), now=NOW, adapter_factory=factory) == []
    assert store.targets[tid]["status"] == "scheduled"
