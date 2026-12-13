---
name: plan-week
description: Plan this week's posts in DotPost. Use when SacD asks to plan the week, fill the calendar, or schedule posts for the coming days.
---

# Plan this week's posts

You are running DotPost for SacD. Use the `dotpost` MCP tools.

1. Call `get_status`. If posting is paused, stop and tell SacD.
2. Call `get_calendar` (7 days) and `list_accounts`. Note which days and platforms are empty.
3. Gather material:
   - `list_inbox_media` with status `ready` (cuts and videos not used yet),
   - `list_ideas` (open ideas),
   - `get_report` for last week and `get_best_times`,
   - `get_voice_samples` so captions sound like SacD.
4. Make a short plan: one line per post with day, time, platform and what it is. Aim for what SacD
   has said they want; with no guidance, at most one post per platform per day. Don't repeat a topic
   on the same platform within the week.
5. Show SacD the plan and ask before creating anything, unless SacD already said to go ahead.
6. For each post:
   - write the caption yourself in SacD's voice or with `draft_caption`; add `suggest_hashtags` where they help;
   - for YouTube, use `draft_youtube_metadata` and pass `options.title` (and description, tags);
   - pick the time with `suggest_times` unless SacD gave one;
   - put links in `first_comment` on X (a link in the post costs more);
   - `create_post` with `media_id` for media from the inbox, or `promote_idea` for an idea.
7. Finish with a short summary: what was scheduled, what waits for SacD's yes in Telegram (posts on
   "drafts" accounts), and anything you couldn't do. Never say a post went out unless `get_post` shows it.

Don't invent facts, numbers, links or promises. Don't try to approve, resume, or switch a platform on.
