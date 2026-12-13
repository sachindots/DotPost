"""The 10-minute and daily jobs, and the built-in agent's daily run."""

from datetime import datetime, timedelta, timezone

from test_api import SETTINGS

from dotpost import jobs
from dotpost.agent.daily import run_daily
from dotpost.api import create_app
from dotpost.client import DotPostClient
from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore


class FakeModel:
    name = "fake"

    def __init__(self, replies):
        self.replies = replies

    def complete(self, system, user, max_tokens=800):
        for key, value in self.replies.items():
            if key in user:
                return value
        return '{"text": "caption in my voice"}'


def agent(store, notes, model):
    app = create_app(SETTINGS, store, notes, model)
    return DotPostClient.in_process(app, "agent-key", "builtin_agent")


def test_daily_agent_drafts_replies_and_turns_clips_into_posts():
    store, notes = MemoryStore({"youtube": True, "instagram": True}), NullNotifier()
    yt = store.create_account({"platform": "youtube", "handle": "me", "credentials_encrypted": "x",
                               "agent_power": "drafts", "enabled": True})
    store.create_account({"platform": "instagram", "handle": "me", "credentials_encrypted": "x",
                          "agent_power": "queue", "enabled": True})
    now = datetime.now(timezone.utc)
    post = store.create_post({"base_text": "my video", "media": [], "thread": [], "status": "posted"},
                             [{"account_id": yt["id"], "scheduled_at": now, "next_attempt_at": now,
                               "status": "posted", "platform_post_id": "v1", "options": {}}])
    tid = post["targets"][0]["id"]
    good = store.insert("comments", {"target_id": tid, "platform_comment_id": "c1", "body": "great video",
                                     "reply_status": "none"})[0]
    spam = store.insert("comments", {"target_id": tid, "platform_comment_id": "c2", "body": "buy followers",
                                     "reply_status": "none"})[0]
    store.insert("media", {"kind": "short", "status": "ready", "drive_file_id": "S1", "title": "FastAPI tip"})
    store.insert("media", {"kind": "reel", "status": "ready", "drive_file_id": "R1", "title": "FastAPI tip"})
    model = FakeModel({"great video": '{"reply": "thank you!"}', "buy followers": '{"reply": null}',
                       "metadata for a YouTube Short": '{"title": "One FastAPI tip", "description": "d", "tags": ["py"]}'})
    result = run_daily(store, agent(store, notes, model), model)
    assert result["replies_drafted"] == [good["id"]]
    comments = {c["id"]: c for c in store.select("comments")}
    assert comments[good["id"]]["reply_status"] == "drafted"
    assert comments[spam["id"]]["reply_status"] == "rejected"
    assert len(result["posts_made"]) == 2
    made = {p["id"]: p for p in store.list_posts()}
    statuses = sorted(made[i]["status"] for i in result["posts_made"])
    assert statuses == ["draft", "scheduled"]  # YouTube account waits for a yes, Instagram is "queue"
    yt_post = next(made[i] for i in result["posts_made"] if made[i]["status"] == "draft")
    assert store.list_targets(yt_post["id"])[0]["options"]["title"] == "One FastAPI tip #Shorts"
    assert all(m["status"] == "used" for m in store.select("media"))
    assert store.select("agent_runs")[0]["agent"] == "builtin_agent"
    # a Telegram ask for the YouTube draft and one for the reply
    assert sum(1 for b in notes.buttons if b) == 2


def test_daily_agent_does_nothing_when_paused():
    store, notes = MemoryStore(), NullNotifier()
    store.update_settings({"paused": True})
    assert run_daily(store, agent(store, notes, FakeModel({})), FakeModel({})) == {"skipped": "paused"}


def test_frequent_and_daily_jobs_keep_going_after_a_failure(monkeypatch):
    store, notes = MemoryStore(), NullNotifier()
    out = jobs.frequent(SETTINGS, store, notes)
    assert out["published"] == 0 and out["reposts"] == 0 and out["replies_sent"] == 0
    monkeypatch.setattr("dotpost.analytics.pull_stats", lambda *a, **k: 1 / 0)
    out = jobs.daily(SETTINGS, store, notes)
    assert "ZeroDivisionError" in out["stats"]["error"]
    assert out["best_times"] == {} and out["comments"] == 0 and "agent" in out


def test_token_warning():
    store, notes = MemoryStore(), NullNotifier()
    store.create_account({"platform": "instagram", "handle": "me", "credentials_encrypted": "x", "enabled": True,
                          "token_expires_at": datetime.now(timezone.utc) + timedelta(days=3)})
    assert len(jobs.token_warnings(store, notes)) == 1
    assert "instagram" in notes.sent[0]
