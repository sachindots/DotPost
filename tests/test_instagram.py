import httpx
import pytest

from dotpost.adapters import AdapterError, MediaRef, PostRequest
from dotpost.adapters.instagram import InstagramAdapter


def make(handler):
    return InstagramAdapter({"access_token": "t", "ig_user_id": "IG1"},
                            httpx.Client(transport=httpx.MockTransport(handler)),
                            poll_interval=0)


def test_reel_flow_with_first_comment():
    calls = []
    statuses = iter(["IN_PROGRESS", "FINISHED"])

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        path = req.url.path
        if path.endswith("/IG1/media"):
            body = dict(httpx.QueryParams(req.content.decode()))
            assert body["media_type"] == "REELS" and body["video_url"] == "https://cdn/x.mp4"
            assert body["caption"] == "hello #ai"
            return httpx.Response(200, json={"id": "C1"})
        if path.endswith("/C1"):
            return httpx.Response(200, json={"status_code": next(statuses)})
        if path.endswith("/IG1/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if path.endswith("/M1") and req.method == "GET":
            return httpx.Response(200, json={"permalink": "https://instagram.com/reel/abc"})
        if path.endswith("/M1/comments"):
            return httpx.Response(200, json={"id": "CM1"})
        raise AssertionError(path)

    ig = make(handler)
    res = ig.publish(PostRequest(text="hello #ai", media=[MediaRef(kind="video", url="https://cdn/x.mp4")],
                                 first_comment="link in bio"))
    assert res.platform_post_id == "M1"
    assert res.url == "https://instagram.com/reel/abc"
    assert res.extra["first_comment_id"] == "CM1"


def test_processing_error_is_not_retried():
    def handler(req):
        if req.url.path.endswith("/IG1/media"):
            return httpx.Response(200, json={"id": "C1"})
        return httpx.Response(200, json={"status_code": "ERROR", "status": "cannot fetch"})

    with pytest.raises(AdapterError) as err:
        make(handler).publish(PostRequest(text="x", media=[MediaRef(kind="image", url="https://a/b.jpg")]))
    assert not err.value.retryable and "cannot fetch" in str(err.value)


def test_validate_limits():
    ig = make(lambda r: httpx.Response(500))
    probs = ig.validate(PostRequest(text="#a " * 31, media=[]))
    assert any("at least one" in p for p in probs) and any("30 hashtags" in p for p in probs)
    probs = ig.validate(PostRequest(text="x", media=[MediaRef(kind="video", path="/tmp/v.mp4")]))
    assert any("public URL" in p for p in probs)
