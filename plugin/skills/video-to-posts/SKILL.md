---
name: video-to-posts
description: Turn one video into posts for every platform with DotPost (YouTube video plus Shorts, Reels, X and LinkedIn clips). Use when SacD gives a video, a script, or says a new video is ready.
---

# Turn this video into posts

Use the `dotpost` MCP tools.

1. Find the video: `list_inbox_media` (kind `long`) or the path / Drive file SacD gave. For a path on
   this computer, `add_media` with kind `long` copies it to Google Drive.
2. Ask SacD for the script or notes if you don't have them; the YouTube description and clips come from them.
3. YouTube long video: `draft_youtube_metadata` (include chapters when the script has timestamps), then
   `create_post` with the video and `options.title`, `options.description`, `options.tags`.
   Time from `suggest_times` for youtube unless SacD gave one.
4. Clips: pick 1-3 strong moments from the script (start and end seconds). `request_cuts` with kinds
   `short`, `reel`, `x_clip`, `linkedin_clip` for the platforms that are on (`list_accounts`).
   The laptop helper cuts them; check with `get_cut_status`. If cuts aren't ready yet, tell SacD what
   is waiting and stop there; run this again later to schedule them.
5. For each ready cut, write a caption for its platform (`draft_caption`), and `create_post` with its
   `media_id`, spreading the clips over the following days with `suggest_times`.
   - YouTube Short: title under 100 characters; add `#Shorts` to the title or description.
   - Instagram Reel: hook in the first line, 5-10 hashtags.
   - X: one or two short sentences; link to the full video in `first_comment`.
   - LinkedIn: a short story or lesson from the video, 3-5 hashtags.
6. If there's a cover image, `set_cover` on the YouTube post.
7. Summarise: what is scheduled when, what waits for SacD's yes, and anything still being cut.

Never say something was posted unless `get_post` shows it posted.
