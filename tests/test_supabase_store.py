import json

import httpx

from dotpost.store import SupabaseStore


def test_claim_is_conditional_and_uses_service_key():
    seen = {}

    def handler(req: httpx.Request):
        seen["params"] = dict(req.url.params)
        seen["headers"] = req.headers
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=[])  # another worker already took it

    s = SupabaseStore("https://p.supabase.co", "svc", httpx.Client(transport=httpx.MockTransport(handler)))
    assert s.claim_target("t1") is False
    assert seen["params"] == {"id": "eq.t1", "status": "eq.scheduled"}
    assert seen["body"] == {"status": "posting"}
    assert seen["headers"]["apikey"] == "svc"
