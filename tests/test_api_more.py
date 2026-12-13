"""The agent-facing API: drafts and approvals, moves, media, comments, links, ideas."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from test_api import AGENT, SETTINGS, add_account, owner_headers

from dotpost.api import create_app
from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore

LATER = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0)


def setup():
    store, notes = MemoryStore(), NullNotifier()
    c = TestClient(create_app(SETTINGS, store, notes))
    c.put("/platforms/x", headers=owner_headers(), json={"enabled": True})  # X starts switched off
    return c, store, notes


def x_post(c, account, headers=AGENT, text="hello", when=LATER):
    return c.post("/posts", headers=headers, json={
        "text": text, "scheduled_at": when.isoformat(), "targets": [{"account_id": account}]})


def test_agent_draft_asks_in_telegram_and_only_owner_decides():
    c, store, notes = setup()
    acc = add_account(c, "x", "drafts")
    r = x_post(c, acc)
    assert r.status_code == 201, r.text
    post = r.json()
    assert post["status"] == "draft"
    assert notes.buttons[-1][0][0] == ("Approve", f"ap:p:{post['id']}")
    assert c.get("/approvals", headers=AGENT).json()[0]["item_id"] == post["id"]
    # an agent can't approve, not even through the generic route
    assert c.post(f"/posts/{post['id']}/approve", headers=AGENT).status_code == 403
    assert c.post(f"/approvals/post/{post['id']}", headers=AGENT, json={"approved": True}).status_code == 403
    r = c.post(f"/approvals/post/{post['id']}", headers=owner_headers(), json={"approved": True})
    assert r.status_code == 200
    targets = c.get(f"/posts/{post['id']}", headers=AGENT).json()["targets"]
    assert [t["status"] for t in targets] == ["scheduled"]
    assert notes.edits and notes.edits[-1][1].startswith("Approved")
    assert c.get("/approvals", headers=AGENT).json() == []
    actions = [a["action"] for a in c.get("/activity", headers=AGENT).json()]
    assert "create_post" in actions and "approved" in actions


def test_queue_account_schedules_without_asking():
    c, _, notes = setup()
    acc = add_account(c, "x", "queue")
    post = x_post(c, acc).json()
    assert post["status"] == "scheduled"
    assert notes.sent == []


def test_agent_edit_on_drafts_account_asks_again():
    c, store, notes = setup()
    acc = add_account(c, "x", "drafts")
    post = x_post(c, acc).json()
    c.post(f"/approvals/post/{post['id']}", headers=owner_headers(), json={"approved": True})
    r = c.patch(f"/posts/{post['id']}", headers=AGENT, json={"text": "hello again"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "draft"
    assert r.json()["targets"][0]["status"] == "draft"
    assert len(c.get("/approvals", headers=AGENT).json()) == 1
    # the owner's own edit stays scheduled
    c.post(f"/approvals/post/{post['id']}", headers=owner_headers(), json={"approved": True})
    r = c.patch(f"/posts/{post['id']}", headers=owner_headers(), json={"text": "owner edit"})
    assert r.json()["targets"][0]["status"] == "scheduled"


def test_cannot_edit_a_post_already_on_a_platform():
    c, store, _ = setup()
    acc = add_account(c, "x", "queue")
    post = x_post(c, acc).json()
    tid = post["targets"][0]["id"]
    store.update_target(tid, {"status": "posted", "platform_post_id": "1"})
    assert c.patch(f"/posts/{post['id']}", headers=AGENT, json={"text": "x"}).status_code == 409


def test_cancel_keeps_published_and_unschedules_uploaded_youtube():
    c, store, _ = setup()
    x = add_account(c, "x", "queue")
    yt = add_account(c, "youtube", "queue")
    r = c.post("/posts", headers=owner_headers(), json={
        "text": "vid", "scheduled_at": LATER.isoformat(),
        "media": [{"kind": "video", "drive_file_id": "abc"}],
        "targets": [{"account_id": x}, {"account_id": yt, "options": {"title": "My video"}}]})
    assert r.status_code == 201, r.text
    post = r.json()
    by = {t["account_id"]: t["id"] for t in post["targets"]}
    store.update_target(by[yt], {"status": "platform_scheduled", "platform_post_id": "vid1"})
    r = c.delete(f"/posts/{post['id']}", headers=AGENT)
    assert r.json()["already_published"] == []
    targets = {t["account_id"]: t for t in store.list_targets(post["id"])}
    assert targets[x]["status"] == "cancelled"
    assert targets[yt]["status"] == "scheduled" and targets[yt]["options"]["cancel"] is True


def test_move_and_calendar():
    c, store, _ = setup()
    acc = add_account(c, "x", "queue")
    post = x_post(c, acc).json()
    tid = post["targets"][0]["id"]
    new = LATER + timedelta(hours=3)
    r = c.post(f"/targets/{tid}/move", headers=AGENT, json={"scheduled_at": new.isoformat()})
    assert r.status_code == 200, r.text
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    assert c.post(f"/targets/{tid}/move", headers=AGENT,
                  json={"scheduled_at": past.isoformat()}).status_code == 422
    cal = c.get("/calendar", headers=AGENT, params={"days": 7}).json()
    assert cal["timezone"] == "Asia/Kolkata"
    assert [i["target_id"] for i in cal["items"]] == [tid]
    assert cal["items"][0]["local_time"].endswith("+05:30")


def test_uploaded_youtube_move_asks_platform_to_reschedule():
    c, store, _ = setup()
    yt = add_account(c, "youtube", "queue")
    post = c.post("/posts", headers=owner_headers(), json={
        "text": "v", "scheduled_at": LATER.isoformat(), "media": [{"kind": "video", "drive_file_id": "d"}],
        "targets": [{"account_id": yt, "options": {"title": "T"}}]}).json()
    tid = post["targets"][0]["id"]
    store.update_target(tid, {"status": "platform_scheduled", "platform_post_id": "v1"})
    t = c.post(f"/targets/{tid}/move", headers=AGENT,
               json={"scheduled_at": (LATER + timedelta(days=1)).isoformat()}).json()
    assert t["status"] == "scheduled" and t["options"]["reschedule"] is True


def test_suggest_times_uses_fallback_and_skips_taken():
    c, _, _ = setup()
    acc = add_account(c, "x", "queue")
    first = c.get("/suggest-times", headers=AGENT, params={"platform": "x"}).json()
    assert len(first) == 3 and "19:30:00+05:30" in first[0]["at"]
    when = datetime.fromisoformat(first[0]["at"])
    x_post(c, acc, when=when)
    second = c.get("/suggest-times", headers=AGENT, params={"platform": "x"}).json()
    assert first[0]["at"] not in [s["at"] for s in second]


def test_media_cuts_and_post_from_media():
    c, store, _ = setup()
    ig = add_account(c, "instagram", "queue")
    long = c.post("/media", headers=AGENT, json={"kind": "long", "drive_file_id": "L1", "title": "Ep 1"}).json()
    assert long["status"] == "ready"
    cuts = c.post(f"/media/{long['id']}/cuts", headers=AGENT,
                  json={"kinds": ["reel", "short", "reel"], "start_s": 10, "end_s": 50}).json()
    assert [m["kind"] for m in cuts] == ["reel", "short"]
    assert all(m["status"] == "cut_requested" and m["spec"]["start_s"] == 10 for m in cuts)
    assert c.post(f"/media/{cuts[0]['id']}/cuts", headers=AGENT, json={"kinds": ["short"]}).status_code == 422
    assert len(c.get(f"/media/{long['id']}", headers=AGENT).json()["cuts"]) == 2
    store.patch("media", {"id": f"eq.{cuts[0]['id']}"}, {"status": "ready", "drive_file_id": "R1"})
    r = c.post("/posts", headers=AGENT, json={
        "text": "reel", "scheduled_at": LATER.isoformat(),
        "media": [{"kind": "video", "media_id": cuts[0]["id"]}], "targets": [{"account_id": ig}]})
    assert r.status_code == 201, r.text
    assert r.json()["media"][0]["drive_file_id"] == "R1"
    assert store.select("media", {"id": f"eq.{cuts[0]['id']}"})[0]["status"] == "used"


def test_local_file_needs_to_exist():
    c, _, _ = setup()
    ig = add_account(c, "instagram", "queue")
    r = c.post("/posts", headers=AGENT, json={
        "text": "x", "media": [{"kind": "video", "path": "/nope/clip.mp4"}], "targets": [{"account_id": ig}]})
    assert r.status_code == 422


def test_local_file_goes_to_drive_when_connected(tmp_path):
    from dotpost.connections import save_connection
    from dotpost.crypto import TokenCipher

    uploaded = []

    class FakeDrive:
        credentials_changed = False

        def __init__(self, creds):
            self.credentials = creds

        def upload(self, path, folder_id=None, mime_type=None):
            uploaded.append(path)
            return {"id": "D9", "mimeType": "video/mp4", "size": "3"}

    store, notes = MemoryStore(), NullNotifier()
    save_connection(store, TokenCipher(SETTINGS.token_key), "google_drive", {"refresh_token": "r"})
    c = TestClient(create_app(SETTINGS, store, notes, drive_factory=FakeDrive))
    ig = add_account(c, "instagram", "queue")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"abc")
    r = c.post("/posts", headers=AGENT, json={
        "text": "x", "media": [{"kind": "video", "path": str(clip)}], "targets": [{"account_id": ig}]})
    assert r.status_code == 201, r.text
    assert r.json()["media"][0] == {"kind": "video", "drive_file_id": "D9", "mime_type": "video/mp4"}
    assert uploaded == [str(clip)]


def test_comment_reply_waits_for_owner_with_edit():
    c, store, notes = setup()
    row = store.insert("comments", {"target_id": "t1", "platform_comment_id": "c1", "author": "ana",
                                    "body": "love it", "reply_status": "none"})[0]
    r = c.post(f"/comments/{row['id']}/draft-reply", headers=AGENT, json={"text": "thank you!"})
    assert r.json()["reply_status"] == "drafted"
    assert notes.buttons[-1][0][1] == ("Reject", f"rj:c:{row['id']}")
    assert len(c.get("/comments/pending", headers=AGENT).json()) == 1
    r = c.post(f"/approvals/comment_reply/{row['id']}", headers=owner_headers(),
               json={"approved": True, "text": "thanks Ana!"})
    assert r.json()["reply_status"] == "approved" and r.json()["reply_draft"] == "thanks Ana!"
    assert c.post(f"/comments/{row['id']}/draft-reply", headers=AGENT, json={"text": "x"}).status_code == 409


def test_hashtag_sets_saved_replies_ideas_links_writing():
    c, store, _ = setup()
    acc = add_account(c, "x", "queue")
    s = c.post("/hashtag-sets", headers=AGENT, json={"name": "dev", "items": ["python", "#ai", " ", "##code"]})
    assert s.json()["items"] == ["#python", "#ai", "#code"]
    c.post("/hashtag-sets", headers=AGENT, json={"name": "dev", "items": ["rust"]})
    assert [h["items"] for h in c.get("/hashtag-sets", headers=AGENT).json()] == [["#rust"]]
    c.post("/saved-replies", headers=AGENT, json={"name": "thanks", "body": "Thank you!"})
    assert c.get("/saved-replies", headers=AGENT).json()[0]["body"] == "Thank you!"
    idea = c.post("/ideas", headers=AGENT, json={"body": "post about FastAPI", "tags": ["dev"]}).json()
    post = c.post(f"/ideas/{idea['id']}/promote", headers=AGENT,
                  json={"targets": [{"account_id": acc}], "scheduled_at": LATER.isoformat()})
    assert post.status_code == 201 and post.json()["base_text"] == "post about FastAPI"
    assert c.get("/ideas", headers=AGENT).json() == []
    assert c.post("/links", headers=AGENT, json={"url": "javascript:alert(1)"}).status_code == 422
    link = c.post("/links", headers=AGENT, json={"url": "https://example.com/a"}).json()
    assert c.post("/links", headers=AGENT, json={"url": "https://example.com/a"}).json()["code"] == link["code"]
    store.insert("link_clicks", {"code": link["code"], "clicked_at": "2026-12-13T10:00:00+00:00"})
    assert c.get(f"/links/{link['code']}", headers=AGENT).json()["by_day"] == {"2026-12-13": 1}
    cap = c.post("/writing/caption", headers=AGENT, json={"notes": "a" * 400, "platform": "x"}).json()
    assert len(cap["text"]) == 280 and cap["model"] == "none"
    meta = c.post("/writing/youtube-metadata", headers=AGENT, json={"notes": "Build an app\nmore"}).json()
    assert meta["title"] == "Build an app"


def test_retry_and_cover():
    c, store, _ = setup()
    yt = add_account(c, "youtube", "queue")
    post = c.post("/posts", headers=owner_headers(), json={
        "text": "v", "scheduled_at": LATER.isoformat(), "media": [{"kind": "video", "drive_file_id": "d"}],
        "targets": [{"account_id": yt, "options": {"title": "T"}}]}).json()
    tid = post["targets"][0]["id"]
    assert c.post(f"/targets/{tid}/retry", headers=AGENT).status_code == 409
    store.update_target(tid, {"status": "failed", "retry_count": 3, "last_error": "boom"})
    t = c.post(f"/targets/{tid}/retry", headers=AGENT).json()
    assert t["status"] == "scheduled" and t["retry_count"] == 0
    r = c.post(f"/posts/{post['id']}/cover", headers=AGENT, json={"drive_file_id": "thumb"})
    assert r.json()["updated_targets"] == [tid]
    assert store.list_targets(post["id"])[0]["options"]["thumbnail_drive_id"] == "thumb"


def test_report_and_best_times_shape():
    c, _, _ = setup()
    r = c.get("/report", headers=AGENT).json()
    assert "platforms" in r or isinstance(r, dict)
    b = c.get("/best-times", headers=AGENT).json()
    assert b["best_times"] == {} and b["timezone"]
