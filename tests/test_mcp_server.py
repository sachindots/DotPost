"""The MCP tools reach the real API with the agent key, so the API's rules hold."""

import asyncio
import json

import pytest
from test_api import AGENT, SETTINGS, add_account, owner_headers

pytest.importorskip("mcp")

from fastapi.testclient import TestClient  # noqa: E402

from dotpost.api import create_app  # noqa: E402
from dotpost.client import DotPostClient  # noqa: E402
from dotpost.mcp_server import build_server  # noqa: E402
from dotpost.notify import NullNotifier  # noqa: E402
from dotpost.store import MemoryStore  # noqa: E402

PLAN_TOOLS = {
    "list_accounts", "get_account_settings", "set_platform_enabled", "list_inbox_media", "get_media",
    "request_cuts", "get_cut_status", "create_post", "update_post", "delete_post", "get_post", "list_posts",
    "schedule_post", "move_post", "suggest_times", "get_calendar", "draft_caption", "suggest_hashtags",
    "draft_youtube_metadata", "get_voice_samples", "list_hashtag_sets", "save_hashtag_set",
    "list_saved_replies", "set_cover", "list_comments", "draft_reply", "list_pending_replies",
    "get_post_stats", "get_account_stats", "get_report", "get_best_times", "suggest_reposts", "list_ideas",
    "create_idea", "promote_idea", "create_short_link", "get_link_clicks", "get_status", "pause_all",
    "resume_all", "list_failures", "retry_post",
}


def setup():
    store, notes = MemoryStore(), NullNotifier()
    app = create_app(SETTINGS, store, notes)
    owner = TestClient(app)
    client = DotPostClient.in_process(app, AGENT["X-API-Key"], "claude_code")
    return build_server(lambda: client), owner, store, notes


def result_data(res):
    content = getattr(res, "content", res)
    if isinstance(content, tuple):
        content = content[0]
    texts = [c.text for c in content if getattr(c, "text", None) is not None]
    return json.loads(texts[0]) if len(texts) == 1 else [json.loads(t) for t in texts]


def run(server, name, **args):
    return asyncio.run(server.call_tool(name, args))


def test_every_planned_tool_is_there():
    server, *_ = setup()
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert PLAN_TOOLS <= names
    assert not {"approve", "approve_post", "resume"} & names


def test_create_post_through_mcp_waits_for_approval():
    server, owner, store, notes = setup()
    owner.put("/platforms/x", headers=owner_headers(), json={"enabled": True})
    acc = add_account(owner, "x", "drafts")
    data = result_data(run(server, "create_post", text="hi from claude",
                           targets=[{"account_id": acc}], scheduled_at="2030-01-01T19:30:00+05:30"))
    assert data["status"] == "draft"
    assert data["created_by"] == "claude_code"
    assert "ap:p:" in notes.buttons[-1][0][0][1]


def test_agent_limits_hold_through_mcp():
    server, owner, store, _ = setup()
    with pytest.raises(Exception, match="only the owner"):
        run(server, "set_platform_enabled", platform="x", enabled=True)
    assert result_data(run(server, "resume_all"))["resumed"] is False
    assert result_data(run(server, "pause_all"))["paused"] is True
    assert store.get_settings()["paused"] is True
