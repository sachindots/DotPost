"""DotPost's MCP server: the tools Claude Code (or any MCP client) uses to run DotPost.

    python -m dotpost.mcp_server          # stdio, which is what the Claude Code plugin starts

Every tool calls the DotPost API with the agent key, so the same rules hold as
everywhere else: on accounts set to "drafts", posts wait for SacD's yes in
Telegram; an agent can pause but never resume, switch a platform off but never
on, and never approve anything. Times are ISO 8601 with a timezone
(for example 2026-12-15T19:30:00+05:30); SacD's timezone is Asia/Kolkata.
"""

from __future__ import annotations

from typing import Any, Callable

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]

from .client import DotPostClient, DotPostError

INSTRUCTIONS = """DotPost is SacD's own social media scheduler for YouTube, Instagram, X and LinkedIn.
You operate it for SacD. Rules:
- Check get_status first. If posting is paused, don't schedule anything; tell SacD.
- Use list_accounts for account ids. A post goes to one or more accounts (targets).
- On accounts set to "drafts", what you create waits for SacD's approval in Telegram. That's expected:
  say it's waiting for their yes. You can't approve, resume or switch a platform on; only SacD can.
- Use suggest_times for posting times unless SacD gave a time. Times need a timezone.
- Write in SacD's voice: read get_voice_samples first, or use draft_caption.
- YouTube needs options.title (under 100 characters, no < or >). Use draft_youtube_metadata.
- X costs money per post ($0.015, $0.20 with a link). Prefer putting links in a first comment.
- Media: use list_inbox_media for videos from SacD's laptop folder, request_cuts for Shorts/Reels/clips,
  then pass media_id in create_post. A file path on this computer is copied to Google Drive.
- Never invent numbers, links or promises that SacD didn't give you."""


def build_server(get_client: Callable[[], DotPostClient]) -> Any:
    mcp = MCPServer("DotPost", instructions=INSTRUCTIONS)

    def call(method: str, path: str, **kw: Any) -> Any:
        try:
            return get_client().call(method, path, **kw)
        except DotPostError as exc:
            raise ToolError(str(exc)) from exc  # the message reaches the agent

    def get(path: str, **params: Any) -> Any:
        return call("GET", path, params=params)

    def post(path: str, body: Any = None) -> Any:
        return call("POST", path, json=body if body is not None else {})

    # ---- accounts --------------------------------------------------------------
    @mcp.tool()
    def list_accounts() -> Any:
        """All connected accounts with their ids, platform, handle, on/off and agent power
        ("drafts" = your posts wait for SacD's yes, "queue" = they are scheduled directly)."""
        return get("/accounts")

    @mcp.tool()
    def get_account_settings(account_id: str) -> Any:
        """One account's settings, including whether its platform is switched on."""
        return get(f"/accounts/{account_id}")

    @mcp.tool()
    def set_platform_enabled(platform: str, enabled: bool) -> Any:
        """Switch a platform (youtube, instagram, x, linkedin) off. Only SacD can switch one on."""
        return call("PUT", f"/platforms/{platform}", json={"enabled": enabled})

    # ---- media -----------------------------------------------------------------
    @mcp.tool()
    def list_inbox_media(status: str | None = "ready", kind: str | None = None, limit: int = 30) -> Any:
        """Videos and images DotPost knows about. status: new, cut_requested, cutting, ready, used,
        failed. kind: long, short, reel, x_clip, linkedin_clip, image, cover."""
        return get("/media", status=status, kind=kind, limit=limit)

    @mcp.tool()
    def get_media(media_id: str) -> Any:
        """One media item and the cuts made from it."""
        return get(f"/media/{media_id}")

    @mcp.tool()
    def add_media(kind: str, path: str | None = None, drive_file_id: str | None = None,
                  public_url: str | None = None, title: str | None = None) -> Any:
        """Add a finished file (for example a cover image or a carousel image). A path on this
        computer is uploaded to SacD's Google Drive first."""
        return post("/media", {"kind": kind, "path": path, "drive_file_id": drive_file_id,
                               "public_url": public_url, "title": title})

    @mcp.tool()
    def request_cuts(media_id: str, kinds: list[str], start_s: float | None = None,
                     end_s: float | None = None, notes: str | None = None) -> Any:
        """Ask the laptop helper to cut a long video into vertical clips. kinds: short (YouTube),
        reel (Instagram), x_clip, linkedin_clip. start_s/end_s pick the part to use."""
        return post(f"/media/{media_id}/cuts", {"kinds": kinds, "start_s": start_s, "end_s": end_s,
                                                "notes": notes})

    @mcp.tool()
    def get_cut_status(media_id: str) -> Any:
        """The cuts requested from a long video and where each one stands."""
        return get(f"/media/{media_id}/cuts")

    # ---- posts -----------------------------------------------------------------
    @mcp.tool()
    def create_post(text: str, targets: list[dict[str, Any]], scheduled_at: str | None = None,
                    media: list[dict[str, Any]] | None = None, thread: list[str] | None = None) -> Any:
        """Create a post for one or more accounts.
        targets: [{"account_id": ..., "text": optional per-platform caption, "first_comment": optional,
                   "options": {...}}]. YouTube options: title (required), description, tags, privacy,
                   made_for_kids, category_id, thumbnail_drive_id. Instagram options: share_to_feed, cover_url.
        media: [{"kind": "video"|"image", "media_id" | "drive_file_id" | "url" | "path": ...}].
        thread: extra X posts after the first. scheduled_at: ISO time with timezone; empty = now."""
        return post("/posts", {"text": text, "targets": targets, "scheduled_at": scheduled_at,
                               "media": media or [], "thread": thread or []})

    @mcp.tool()
    def update_post(post_id: str, text: str | None = None, media: list[dict[str, Any]] | None = None,
                    thread: list[str] | None = None, targets: list[dict[str, Any]] | None = None) -> Any:
        """Change a post that hasn't gone out yet. On "drafts" accounts it goes back to SacD for a yes."""
        body = {k: v for k, v in {"text": text, "media": media, "thread": thread, "targets": targets}.items()
                if v is not None}
        return call("PATCH", f"/posts/{post_id}", json=body)

    @mcp.tool()
    def delete_post(post_id: str) -> Any:
        """Cancel the parts of a post that haven't gone out. Published posts stay up."""
        return call("DELETE", f"/posts/{post_id}")

    @mcp.tool()
    def get_post(post_id: str) -> Any:
        """A post with each target's status, time, link and last error."""
        return get(f"/posts/{post_id}")

    @mcp.tool()
    def list_posts(status: str | None = None, limit: int = 30) -> Any:
        """Recent posts, newest first. status: draft, scheduled, posted, failed, cancelled."""
        return get("/posts", status=status, limit=limit)

    # ---- schedule --------------------------------------------------------------
    @mcp.tool()
    def schedule_post(post_id: str, scheduled_at: str) -> Any:
        """Set a new time for every part of a post that hasn't gone out."""
        return post(f"/posts/{post_id}/schedule", {"scheduled_at": scheduled_at})

    @mcp.tool()
    def move_post(target_id: str, scheduled_at: str) -> Any:
        """Move one target (one platform's copy of a post) to a new time."""
        return post(f"/targets/{target_id}/move", {"scheduled_at": scheduled_at})

    @mcp.tool()
    def suggest_times(platform: str, count: int = 3) -> Any:
        """Good free posting times for a platform, from SacD's own numbers (7:30 PM IST until there
        is enough history), keeping posts on one platform 90 minutes apart."""
        return get("/suggest-times", platform=platform, count=count)

    @mcp.tool()
    def get_calendar(start: str | None = None, days: int = 7) -> Any:
        """What's planned, day by day in SacD's timezone. start: YYYY-MM-DD (default today)."""
        return get("/calendar", start=start, days=days)

    # ---- writing ---------------------------------------------------------------
    @mcp.tool()
    def draft_caption(notes: str, platform: str) -> Any:
        """A caption in SacD's voice from notes, using DotPost's built-in model."""
        return post("/writing/caption", {"notes": notes, "platform": platform})

    @mcp.tool()
    def suggest_hashtags(text: str, platform: str, count: int = 10) -> Any:
        """Hashtag ideas for a caption. SacD can edit them."""
        return post("/writing/hashtags", {"text": text, "platform": platform, "count": count})

    @mcp.tool()
    def draft_youtube_metadata(notes: str, is_short: bool = False, duration_s: float | None = None) -> Any:
        """Title, description, tags and chapters for a YouTube video from notes or a script."""
        return post("/writing/youtube-metadata", {"notes": notes, "is_short": is_short,
                                                  "duration_s": duration_s})

    @mcp.tool()
    def get_voice_samples(limit: int = 15) -> Any:
        """Examples of SacD's writing (past posts and scripts). Read these before writing captions."""
        return get("/voice-samples", limit=limit)

    @mcp.tool()
    def add_voice_sample(body: str, source: str = "script", platform: str | None = None) -> Any:
        """Save a piece of SacD's own writing (a script or a post SacD wrote) as a voice sample."""
        return post("/voice-samples", {"body": body, "source": source, "platform": platform})

    # ---- hashtag sets, saved replies, covers ------------------------------------
    @mcp.tool()
    def list_hashtag_sets() -> Any:
        """Saved hashtag sets."""
        return get("/hashtag-sets")

    @mcp.tool()
    def save_hashtag_set(name: str, items: list[str]) -> Any:
        """Save or replace a named hashtag set."""
        return post("/hashtag-sets", {"name": name, "items": items})

    @mcp.tool()
    def list_saved_replies() -> Any:
        """Saved replies SacD likes to use for comments."""
        return get("/saved-replies")

    @mcp.tool()
    def set_cover(post_id: str, media_id: str | None = None, drive_file_id: str | None = None,
                  url: str | None = None) -> Any:
        """Set the YouTube thumbnail (Drive image) or Instagram Reel cover (image URL) of a post."""
        return post(f"/posts/{post_id}/cover", {"media_id": media_id, "drive_file_id": drive_file_id,
                                                 "url": url})

    # ---- comments --------------------------------------------------------------
    @mcp.tool()
    def list_comments(status: str | None = "none", limit: int = 30) -> Any:
        """Comments on SacD's posts. status: none (no reply yet), drafted, approved, sent, rejected."""
        return get("/comments", status=status, limit=limit)

    @mcp.tool()
    def draft_reply(comment_id: str, text: str) -> Any:
        """Draft a reply to a comment. It goes out only after SacD approves it in Telegram."""
        return post(f"/comments/{comment_id}/draft-reply", {"text": text})

    @mcp.tool()
    def list_pending_replies() -> Any:
        """Reply drafts waiting for SacD's yes."""
        return get("/comments/pending")

    # ---- analytics ---------------------------------------------------------------
    @mcp.tool()
    def get_post_stats(target_id: str) -> Any:
        """Daily numbers for one published post (views, likes, comments, shares, saves)."""
        return get(f"/stats/posts/{target_id}")

    @mcp.tool()
    def get_account_stats(account_id: str) -> Any:
        """Daily follower and reach numbers for an account."""
        return get(f"/stats/accounts/{account_id}")

    @mcp.tool()
    def get_report(start: str | None = None, end: str | None = None) -> Any:
        """Totals per platform, top posts, follower change, link clicks and X spend for a period
        (YYYY-MM-DD, default the last 7 days)."""
        return get("/report", start=start, end=end)

    @mcp.tool()
    def get_best_times() -> Any:
        """The best posting times DotPost has learnt per platform."""
        return get("/best-times")

    @mcp.tool()
    def suggest_reposts() -> Any:
        """Pick SacD's best older posts and ask SacD in Telegram whether to post them again."""
        return post("/reposts/suggest")

    # ---- ideas -------------------------------------------------------------------
    @mcp.tool()
    def list_ideas(status: str = "open") -> Any:
        """The idea board. status: open, used, dropped."""
        return get("/ideas", status=status)

    @mcp.tool()
    def create_idea(body: str, tags: list[str] | None = None) -> Any:
        """Add an idea to the board."""
        return post("/ideas", {"body": body, "tags": tags or []})

    @mcp.tool()
    def promote_idea(idea_id: str, targets: list[dict[str, Any]], text: str | None = None,
                     scheduled_at: str | None = None) -> Any:
        """Turn an idea into a post (same targets format as create_post)."""
        return post(f"/ideas/{idea_id}/promote", {"targets": targets, "text": text,
                                                   "scheduled_at": scheduled_at})

    # ---- links ---------------------------------------------------------------------
    @mcp.tool()
    def create_short_link(url: str, post_id: str | None = None) -> Any:
        """A DotPost short link that counts clicks."""
        return post("/links", {"url": url, "post_id": post_id})

    @mcp.tool()
    def get_link_clicks(code: str) -> Any:
        """Clicks on a short link, per day."""
        return get(f"/links/{code}")

    # ---- control -------------------------------------------------------------------
    @mcp.tool()
    def get_status() -> Any:
        """Paused or not, which platforms are on, what waits for SacD, failures and X spend."""
        return get("/status")

    @mcp.tool()
    def pause_all() -> Any:
        """Stop all posting at once. Only SacD can start it again."""
        return post("/control/pause")

    @mcp.tool()
    def resume_all() -> Any:
        """Agents can't resume posting. This tells you how SacD does it."""
        return {"resumed": False,
                "message": "Only SacD can resume posting: /resume in Telegram, or the switch in the dashboard."}

    @mcp.tool()
    def list_failures() -> Any:
        """Posts that didn't go out, with the error."""
        return get("/failures")

    @mcp.tool()
    def retry_post(target_id: str) -> Any:
        """Try a failed or held target again in the next posting run."""
        return post(f"/targets/{target_id}/retry")

    @mcp.tool()
    def get_activity(limit: int = 30) -> Any:
        """What SacD, Claude Code and the built-in agent did recently."""
        return get("/activity", limit=limit)

    return mcp


def main() -> None:
    from .client import client_from_env

    holder: dict[str, DotPostClient] = {}

    def get_client() -> DotPostClient:
        if "c" not in holder:
            holder["c"] = client_from_env("claude_code")
        return holder["c"]

    build_server(get_client).run()


if __name__ == "__main__":
    main()
