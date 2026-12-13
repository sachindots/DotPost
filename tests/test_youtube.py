import json
from datetime import datetime, timedelta, timezone

import httpx

from dotpost.adapters import MediaRef, PostRequest
from dotpost.adapters.youtube import YouTubeAdapter


def make(tmp_path, handler):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\0" * 1000)
    creds = {"client_id": "id", "client_secret": "s", "refresh_token": "r"}
    return YouTubeAdapter(creds, httpx.Client(transport=httpx.MockTransport(handler))), str(video)


def test_scheduled_upload_sets_private_and_publish_at(tmp_path):
    seen = {}

    def handler(req: httpx.Request):
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if req.method == "POST" and "upload/youtube/v3/videos" in str(req.url):
            seen["meta"] = json.loads(req.content)
            seen["auth"] = req.headers["Authorization"]
            return httpx.Response(200, headers={"Location": "https://upload.example/session"})
        if req.method == "PUT":
            seen["range"] = req.headers["Content-Range"]
            return httpx.Response(200, json={"id": "VID123"})
        raise AssertionError(req.url)

    yt, path = make(tmp_path, handler)
    when = datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)
    res = yt.publish(PostRequest(
        text="My title\nLong description", media=[MediaRef(kind="video", path=path)],
        publish_at=when, options={"tags": ["ai"]},
    ))
    assert res.platform_post_id == "VID123" and res.status == "scheduled"
    assert seen["meta"]["status"] == {
        "privacyStatus": "private", "selfDeclaredMadeForKids": False,
        "publishAt": "2026-12-20T14:00:00Z"}
    assert seen["meta"]["snippet"]["title"] == "My title"
    assert seen["auth"] == "Bearer tok"
    assert seen["range"] == "bytes 0-999/1000"
    assert yt.credentials_changed


def test_validate_catches_problems(tmp_path):
    yt, _ = make(tmp_path, lambda r: httpx.Response(500))
    probs = yt.validate(PostRequest(text="x" * 120, options={"privacy": "secret"}))
    assert any("exactly one video" in p for p in probs)
    assert any("100 characters" in p for p in probs)
    assert any("privacy" in p for p in probs)


def test_expired_refresh_token_message(tmp_path):
    yt, path = make(tmp_path, lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    try:
        yt.access_token()
    except Exception as exc:
        assert "7 days" in str(exc) and not exc.retryable
    else:
        raise AssertionError("expected failure")
