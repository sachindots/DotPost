import json

import httpx

from dotpost.adapters import PostRequest
from dotpost.adapters.x import XAdapter


def test_link_moves_to_reply_and_cost_estimate():
    bodies = []

    def handler(req: httpx.Request):
        if req.url.path == "/2/oauth2/token":
            return httpx.Response(200, json={"access_token": "a", "refresh_token": "r2", "expires_in": 7200})
        if req.url.path == "/2/tweets":
            bodies.append(json.loads(req.content))
            return httpx.Response(201, json={"data": {"id": str(len(bodies))}})
        raise AssertionError(req.url)

    x = XAdapter({"client_id": "c", "refresh_token": "r"}, httpx.Client(transport=httpx.MockTransport(handler)))
    req = PostRequest(text="New video is out https://youtu.be/abc")
    assert x.estimate_cost_usd(req) == 0.215  # 0.015 main post + 0.20 reply with the link
    res = x.publish(req)
    assert bodies[0] == {"text": "New video is out"}
    assert bodies[1] == {"text": "https://youtu.be/abc", "reply": {"in_reply_to_tweet_id": "1"}}
    assert res.extra["thread_ids"] == ["1", "2"]
    assert x.credentials["refresh_token"] == "r2"


def test_too_long():
    x = XAdapter({}, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert x.validate(PostRequest(text="a" * 281))
