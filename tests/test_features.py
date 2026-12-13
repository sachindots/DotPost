"""Writing, best times, analytics, comments, reposts, LinkedIn, Drive and media prep."""

import json
import os
from datetime import date, datetime, timedelta, timezone

import httpx

from dotpost import analytics, engagement, scheduling
from dotpost.adapters import AdapterError, CommentItem, MediaRef, PostRequest, PostStats
from dotpost.adapters.linkedin import LinkedInAdapter, to_little_text
from dotpost.agent import writer
from dotpost.agent.provider import EchoProvider, OpenAICompatible, parse_json
from dotpost.approvals import decide
from dotpost.connections import get_connection, save_connection
from dotpost.crypto import TokenCipher
from dotpost.drive import Drive
from dotpost.media import MediaResolver
from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore

UTC = timezone.utc
CIPHER = TokenCipher(TokenCipher.generate_key())


# ---- model and writing -------------------------------------------------------
def test_parse_json_handles_thinking_and_fences():
    assert parse_json('<think>hmm {"a": 0}</think>```json\n{"text": "hi"}\n```') == {"text": "hi"}
    assert parse_json('Sure! ["#a", "#b"] done') == ["#a", "#b"]


def test_openai_compatible_retries_then_answers(monkeypatch):
    monkeypatch.setattr("dotpost.agent.provider.time.sleep", lambda s: None)
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        if len(calls) == 1:
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"text": "ok"}'}}]})

    p = OpenAICompatible("https://api.example/v1", "k", "m", httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.complete("sys", "user") == '{"text": "ok"}'
    assert calls[1]["model"] == "m" and calls[1]["messages"][0]["role"] == "system"


class Fixed:
    name = "fixed"

    def __init__(self, reply):
        self.reply = reply
        self.prompts = []

    def complete(self, system, user, max_tokens=800):
        self.prompts.append((system, user))
        return self.reply


def test_writer_uses_voice_and_limits():
    model = Fixed('{"text": "' + "a" * 400 + '"}')
    out = writer.draft_caption(model, ["my own words"], "notes", "x")
    assert len(out["text"]) == 280 and "my own words" in model.prompts[0][0]
    tags = writer.suggest_hashtags(Fixed('{"hashtags": ["python", "#Python", "#ai tools"]}'), "t", "x")
    assert tags == ["#python", "#aitools"]
    meta = writer.youtube_metadata(Fixed('{"title": "<b>Hi</b>", "description": "d", "tags": ["t"], '
                                         '"chapters": [{"at": "00:00", "title": "Intro"}]}'), [], "n")
    assert meta["title"] == "bHi/b" and meta["description"].endswith("00:00 Intro")
    assert writer.draft_reply(EchoProvider(), [], "c", "p") is None


# ---- best times ----------------------------------------------------------------
def test_best_times_learnt_from_numbers():
    store = MemoryStore()
    acc = store.create_account({"platform": "youtube", "handle": "me", "credentials_encrypted": "x"})
    ist = timezone(timedelta(hours=5, minutes=30))
    rows = []
    for week in range(4):  # Thursdays 19:30 do well, Mondays 09:00 don't
        for when, views in ((datetime(2026, 11, 5, 19, 30, tzinfo=ist), 900), (datetime(2026, 11, 2, 9, 0, tzinfo=ist), 100)):
            rows.append((when + timedelta(weeks=week), views))
    for when, views in rows:
        post = store.create_post({"base_text": "", "status": "posted"},
                                 [{"account_id": acc["id"], "status": "posted", "posted_at": when,
                                   "scheduled_at": when, "next_attempt_at": when}])
        store.insert("post_stats", {"target_id": post["targets"][0]["id"], "captured_on": "2026-12-01",
                                    "views": views})
    best = scheduling.compute_best_times(store)
    assert best["youtube"] == [{"dow": 3, "hour": 19, "minute": 30, "score": 1.8, "posts": 4}]
    now = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)  # a Monday
    times = scheduling.suggest_times(store.get_settings(), "youtube", count=2, now=now)
    assert times[0]["at"] == "2026-12-17T19:30:00+05:30"
    fallback = scheduling.suggest_times(store.get_settings(), "x", count=1, now=now)
    assert fallback[0]["at"] == "2026-12-14T19:30:00+05:30"


# ---- analytics -------------------------------------------------------------------
class StatsAdapter:
    credentials_changed = False
    credentials = {}

    def __init__(self, platform):
        self.platform = platform

    def get_stats(self, pid):
        return PostStats(platform_post_id=pid, views=100, likes=7)

    def get_account_stats(self):
        from dotpost.adapters import AccountStats
        return AccountStats(followers=50)

    def list_comments(self, pid):
        return [CommentItem("c1", "ana", "nice", is_own=False), CommentItem("c2", "me", "thanks", is_own=True)]

    def reply_comment(self, pid, cid, text):
        if text == "fail":
            raise AdapterError("nope")
        return "r1"


def posted_store(platform="youtube", age_days=1):
    store = MemoryStore()
    acc = store.create_account({"platform": platform, "handle": "me",
                                "credentials_encrypted": CIPHER.encrypt({"t": 1})})
    when = datetime.now(UTC) - timedelta(days=age_days)
    post = store.create_post({"base_text": "my post", "status": "posted"},
                             [{"account_id": acc["id"], "status": "posted", "posted_at": when,
                               "scheduled_at": when, "next_attempt_at": when, "platform_post_id": "p1"}])
    return store, acc, post["targets"][0]["id"]


def test_pull_stats_and_report():
    store, acc, tid = posted_store()
    store.update_settings({"x_monthly_limit_usd": 5})
    counts = analytics.pull_stats(store, CIPHER, adapter_factory=lambda p, c: StatsAdapter(p))
    assert counts["posts"] == 1 and counts["accounts"] == 1
    today = datetime.now(UTC).date()
    r = analytics.report(store, today - timedelta(days=6), today)
    assert r["platforms"]["youtube"]["views"] == 100 and r["top_posts"][0]["target_id"] == tid


def test_x_reads_stop_at_spend_limit():
    store, acc, tid = posted_store("x")
    store.update_settings({"x_monthly_limit_usd": 0, "x_spend_month_usd": 0})
    counts = analytics.pull_stats(store, CIPHER, adapter_factory=lambda p, c: StatsAdapter(p))
    assert counts["posts"] == 0 and counts["skipped"] == 1


# ---- comments and reposts -----------------------------------------------------------
def test_comments_sync_and_only_approved_replies_go_out():
    store, acc, tid = posted_store("youtube")
    factory = lambda p, c: StatsAdapter(p)  # noqa: E731
    assert engagement.sync_comments(store, CIPHER, adapter_factory=factory) == 1
    assert engagement.sync_comments(store, CIPHER, adapter_factory=factory) == 0  # no duplicates
    c = store.select("comments")[0]
    store.patch("comments", {"id": f"eq.{c['id']}"}, {"reply_status": "drafted", "reply_draft": "thanks!"})
    notes = NullNotifier()
    assert engagement.send_approved_replies(store, CIPHER, notes, adapter_factory=factory) == 0
    decide(store, notes, "comment_reply", c["id"], True)
    assert engagement.send_approved_replies(store, CIPHER, notes, adapter_factory=factory) == 1
    assert store.select("comments")[0]["reply_status"] == "sent"


def test_failed_reply_goes_back_to_draft_with_alert():
    store, acc, tid = posted_store("youtube")
    store.insert("comments", {"target_id": tid, "platform_comment_id": "c9", "reply_status": "approved",
                              "reply_draft": "fail"})
    notes = NullNotifier()
    engagement.send_approved_replies(store, CIPHER, notes, adapter_factory=lambda p, c: StatsAdapter(p))
    assert store.select("comments")[0]["reply_status"] == "drafted" and "didn't go out" in notes.sent[0]


def test_reposts_suggested_then_scheduled_after_yes():
    store, acc, tid = posted_store("youtube", age_days=40)
    store.insert("post_stats", {"target_id": tid, "captured_on": "2026-12-01", "views": 500})
    notes = NullNotifier()
    made = engagement.suggest_reposts(store, notes)
    assert len(made) == 1 and notes.buttons[0][0][0][1] == f"ap:r:{made[0]['id']}"
    assert engagement.suggest_reposts(store, notes) == []  # asked once
    assert engagement.schedule_approved_reposts(store) == 0
    decide(store, notes, "repost", made[0]["id"], True)
    assert engagement.schedule_approved_reposts(store) == 1
    assert store.select("reposts")[0]["status"] == "scheduled"
    new_post = [p for p in store.list_posts() if p["id"] != store.select("post_targets", {"id": f"eq.{tid}"})[0]["post_id"]]
    assert new_post and new_post[0]["status"] == "scheduled"


# ---- LinkedIn ------------------------------------------------------------------------
def test_little_text_escapes_and_keeps_hashtags():
    assert to_little_text("Hi (there) #python") == "Hi \\(there\\) {hashtag|\\#|python}"


def test_linkedin_publish_with_image_and_first_comment(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"png")
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, req.headers.get("LinkedIn-Version")))
        if req.url.path == "/rest/images":
            return httpx.Response(200, json={"value": {"uploadUrl": "https://up.example/x", "image": "urn:li:image:1"}})
        if req.url.host == "up.example":
            return httpx.Response(201)
        if req.url.path == "/rest/posts":
            body = json.loads(req.content)
            assert body["content"]["media"]["id"] == "urn:li:image:1"
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"})
        if "/socialActions/" in req.url.path:
            return httpx.Response(201, json={})
        return httpx.Response(404)

    ad = LinkedInAdapter({"access_token": "t", "author_urn": "urn:li:person:me"},
                         httpx.Client(transport=httpx.MockTransport(handler)))
    res = ad.publish(PostRequest(text="hello", media=[MediaRef(kind="image", path=str(img))],
                                 first_comment="link in here"))
    assert res.platform_post_id == "urn:li:share:9" and res.extra == {}
    assert ("POST", "/rest/posts", "202510") in seen and any("/socialActions/" in s[1] for s in seen)


def test_linkedin_expired_token_is_clear():
    ad = LinkedInAdapter({"access_token": "t", "author_urn": "u", "expires_at": 1})
    try:
        ad.publish(PostRequest(text="x"))
    except AdapterError as exc:
        assert "expired" in str(exc)


# ---- Drive and media prep -------------------------------------------------------------
def test_drive_resumable_upload_and_download(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"0123456789")

    def handler(req):
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})
        if req.method == "POST" and "upload" in req.url.path:
            assert json.loads(req.content)["parents"] == ["F1"]
            return httpx.Response(200, headers={"Location": "https://upload.example/session"})
        if req.method == "PUT":
            return httpx.Response(200, json={"id": "D1", "name": "v.mp4", "mimeType": "video/mp4", "size": "10"})
        if req.method == "GET":
            return httpx.Response(200, content=b"video-bytes")
        return httpx.Response(404)

    d = Drive({"client_id": "c", "client_secret": "s", "refresh_token": "r"},
              httpx.Client(transport=httpx.MockTransport(handler)))
    assert d.upload(str(f), folder_id="F1")["id"] == "D1"
    path = d.download("D1", ".mp4")
    assert open(path, "rb").read() == b"video-bytes"
    os.unlink(path)
    assert d.credentials_changed


def test_media_resolver_downloads_drive_and_signs_instagram_images(tmp_path):
    store = MemoryStore()
    save_connection(store, CIPHER, "google_drive", {"refresh_token": "r"})
    assert get_connection(store, CIPHER, "google_drive") == {"refresh_token": "r"}

    class FakeDrive:
        credentials_changed = False

        def __init__(self, creds):
            pass

        def download(self, fid, suffix=""):
            p = tmp_path / f"{fid}{suffix}"
            p.write_bytes(b"x")
            return str(p)

    class FakeStorage:
        def __init__(self):
            self.deleted = []

        def put_signed(self, path):
            return "tmp/k", "https://sb.example/signed"

        def delete(self, key):
            self.deleted.append(key)

    storage = FakeStorage()
    r = MediaResolver(store, CIPHER, storage=storage, drive_factory=FakeDrive)
    req = PostRequest(text="t", media=[MediaRef(kind="video", drive_file_id="V", mime_type="video/mp4"),
                                       MediaRef(kind="image", drive_file_id="I", mime_type="image/png")],
                      options={"thumbnail_drive_id": "T"})
    out = r.prepare("instagram", req)
    assert out.options["resumable"] is True and out.media[0].path.endswith("V.mp4")
    assert out.media[1].url == "https://sb.example/signed" and out.options["thumbnail_path"]
    yt = r.prepare("youtube", PostRequest(text="t", media=[MediaRef(kind="video", drive_file_id="V")]))
    assert yt.media[0].path == out.media[0].path  # downloaded once
    r.cleanup()
    assert not os.path.exists(out.media[0].path) and storage.deleted == ["tmp/k"]
