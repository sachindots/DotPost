from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient

from dotpost.api import create_app
from dotpost.config import Settings
from dotpost.crypto import TokenCipher
from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore

SECRET = "test-jwt-secret-that-is-long-enough-1234"
SETTINGS = Settings(supabase_jwt_secret=SECRET, owner_emails=("owner@example.com",),
                    token_key=TokenCipher.generate_key(), agent_api_key="agent-key", job_secret="job")


def owner_headers(email="owner@example.com"):
    tok = jwt.encode({"email": email, "aud": "authenticated",
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


AGENT = {"X-API-Key": "agent-key", "X-Agent": "claude_code"}


def client():
    store = MemoryStore()
    return TestClient(create_app(SETTINGS, store, NullNotifier())), store


def add_account(c, platform="instagram", power="drafts"):
    r = c.post("/accounts", headers=owner_headers(), json={
        "platform": platform, "handle": "@me", "credentials": {"access_token": "secret"},
        "agent_power": power})
    assert r.status_code == 201, r.text
    assert "credentials_encrypted" not in r.json()
    return r.json()["id"]


def test_auth_rules():
    c, _ = client()
    assert c.get("/status").status_code == 401
    assert c.get("/status", headers=owner_headers("stranger@example.com")).status_code == 403
    assert c.get("/status", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/status", headers=AGENT).status_code == 200


def test_agent_cannot_add_accounts_or_switch_platforms_on():
    c, _ = client()
    r = c.post("/accounts", headers=AGENT, json={"platform": "x", "handle": "@me", "credentials": {}})
    assert r.status_code == 403
    assert c.put("/platforms/x", headers=AGENT, json={"enabled": True}).status_code == 403
    assert c.put("/platforms/instagram", headers=AGENT, json={"enabled": False}).json()["instagram"] is False
    assert c.put("/platforms/x", headers=owner_headers(), json={"enabled": True}).json()["x"] is True


def test_agent_post_waits_as_draft_until_owner_approves():
    c, store = client()
    acc = add_account(c, power="drafts")
    body = {"text": "hello", "media": [{"kind": "image", "url": "https://a/b.jpg"}],
            "targets": [{"account_id": acc}]}
    r = c.post("/posts", headers=AGENT, json=body)
    assert r.status_code == 201, r.text
    post = r.json()
    assert post["status"] == "draft" and post["targets"][0]["status"] == "draft"
    assert post["created_by"] == "claude_code"
    assert c.post(f"/posts/{post['id']}/approve", headers=AGENT).status_code == 403
    assert c.post(f"/posts/{post['id']}/approve", headers=owner_headers()).json()["status"] == "scheduled"


def test_queue_power_and_validation():
    c, _ = client()
    acc = add_account(c, power="queue")
    bad = c.post("/posts", headers=AGENT, json={"text": "x", "targets": [{"account_id": acc}]})
    assert bad.status_code == 422 and "instagram" in bad.json()["detail"]["problems"]
    ok = c.post("/posts", headers=AGENT, json={
        "text": "x", "media": [{"kind": "image", "url": "https://a/b.jpg"}], "targets": [{"account_id": acc}]})
    assert ok.json()["targets"][0]["status"] == "scheduled"


def test_x_post_is_held_while_x_is_off():
    c, _ = client()
    acc = add_account(c, platform="x")
    r = c.post("/posts", headers=owner_headers(), json={"text": "hi", "targets": [{"account_id": acc}]})
    assert r.json()["targets"][0]["status"] == "held"


def test_pause_and_resume():
    c, _ = client()
    assert c.post("/control/pause", headers=AGENT).json() == {"paused": True}
    assert c.post("/control/resume", headers=AGENT).status_code == 403
    assert c.post("/control/resume", headers=owner_headers()).json() == {"paused": False}


def test_job_needs_secret():
    c, _ = client()
    assert c.post("/jobs/publish-due").status_code == 401
    assert c.post("/jobs/publish-due", headers={"X-Job-Secret": "job"}).json() == {"processed": 0}
