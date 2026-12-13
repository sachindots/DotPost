"""YouTube Data API v3 adapter.

Credentials: {"client_id", "client_secret", "refresh_token", "access_token"?, "expires_at"?}
from scripts/youtube_auth.py. Uploads use the resumable protocol. A post with
publish_at is uploaded private with status.publishAt, and YouTube makes it public
at that time, so a sleeping server never makes a video late.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
from datetime import timezone
from typing import Any

import httpx

from .base import (
    AccountStats,
    Adapter,
    AdapterError,
    CommentItem,
    Platform,
    PostRequest,
    PostResult,
    PostStats,
    raise_for_platform,
)

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
API_URL = "https://www.googleapis.com/youtube/v3"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    # needed to read and answer comments
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
CHUNK = 8 * 1024 * 1024  # must be a multiple of 256 KiB
PRIVACY = {"public", "private", "unlisted"}


class YouTubeAdapter(Adapter):
    platform = Platform.YOUTUBE
    native_scheduling = True

    # ---- auth -------------------------------------------------------------
    def access_token(self) -> str:
        c = self.credentials
        if c.get("access_token") and float(c.get("expires_at", 0)) - 60 > time.time():
            return c["access_token"]
        for key in ("client_id", "client_secret", "refresh_token"):
            if not c.get(key):
                raise AdapterError(f"YouTube credentials are missing {key}; run scripts/youtube_auth.py")
        resp = self.client.post(
            TOKEN_URL,
            data={
                "client_id": c["client_id"],
                "client_secret": c["client_secret"],
                "refresh_token": c["refresh_token"],
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code == 400 and "invalid_grant" in resp.text:
            raise AdapterError(
                "YouTube refresh token was refused (expired or revoked). If the Google app is "
                "still in Testing, tokens last 7 days: publish the app or sign in again.",
                retryable=False,
                status_code=400,
            )
        raise_for_platform(resp, "youtube")
        data = resp.json()
        c["access_token"] = data["access_token"]
        c["expires_at"] = time.time() + int(data.get("expires_in", 3600))
        self.credentials_changed = True
        return c["access_token"]

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token()}"}

    # ---- posting ----------------------------------------------------------
    def validate(self, req: PostRequest) -> list[str]:
        problems = []
        videos = [m for m in req.media if m.kind == "video"]
        if len(videos) != 1:
            problems.append("YouTube needs exactly one video")
        elif not (videos[0].path or videos[0].url):
            problems.append("YouTube video needs a local path or a URL")
        elif videos[0].path and not os.path.exists(videos[0].path):
            problems.append(f"video file not found: {videos[0].path}")
        title = req.options.get("title") or req.text.split("\n", 1)[0]
        if not title.strip():
            problems.append("YouTube needs a title")
        if len(title) > 100:
            problems.append("YouTube title is longer than 100 characters")
        if any(ch in title for ch in "<>"):
            problems.append("YouTube title cannot contain < or >")
        desc = req.options.get("description", req.text)
        if len(desc.encode()) > 5000:
            problems.append("YouTube description is longer than 5000 bytes")
        privacy = req.options.get("privacy", "public")
        if privacy not in PRIVACY:
            problems.append(f"privacy must be one of {sorted(PRIVACY)}")
        if req.publish_at is not None and req.publish_at.tzinfo is None:
            problems.append("publish_at must include a timezone")
        return problems

    def _metadata(self, req: PostRequest) -> dict[str, Any]:
        o = req.options
        title = (o.get("title") or req.text.split("\n", 1)[0]).strip()
        status: dict[str, Any] = {
            "privacyStatus": o.get("privacy", "public"),
            "selfDeclaredMadeForKids": bool(o.get("made_for_kids", False)),
        }
        if req.publish_at is not None:
            # YouTube only honours publishAt on private videos.
            status["privacyStatus"] = "private"
            status["publishAt"] = (
                req.publish_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            )
        return {
            "snippet": {
                "title": title,
                "description": o.get("description", req.text),
                "tags": list(o.get("tags", [])),
                "categoryId": str(o.get("category_id", "28")),  # 28 = Science & Technology
            },
            "status": status,
        }

    def publish(self, req: PostRequest) -> PostResult:
        problems = self.validate(req)
        if problems:
            raise AdapterError("; ".join(problems))
        video = next(m for m in req.media if m.kind == "video")
        path, cleanup = video.path, False
        if not path:
            path, cleanup = self._download(video.url), True
        try:
            video_id = self._upload(path, video.mime_type, self._metadata(req))
        finally:
            if cleanup:
                os.unlink(path)
        if req.options.get("thumbnail_path"):
            self._set_thumbnail(video_id, req.options["thumbnail_path"])
        return PostResult(
            platform_post_id=video_id,
            url=f"https://www.youtube.com/watch?v={video_id}",
            status="scheduled" if req.publish_at else "posted",
        )

    def _download(self, url: str) -> str:
        import tempfile

        fd, tmp = tempfile.mkstemp(suffix=".mp4")
        with os.fdopen(fd, "wb") as fh, self.client.stream("GET", url, follow_redirects=True) as r:
            raise_for_platform(r, "youtube (media download)")
            for chunk in r.iter_bytes():
                fh.write(chunk)
        return tmp

    def _upload(self, path: str, mime: str | None, metadata: dict[str, Any]) -> str:
        size = os.path.getsize(path)
        mime = mime or mimetypes.guess_type(path)[0] or "video/mp4"
        start = self.client.post(
            UPLOAD_URL,
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                **self._auth(),
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": mime,
                "X-Upload-Content-Length": str(size),
            },
            content=json.dumps(metadata),
        )
        raise_for_platform(start, "youtube")
        session_url = start.headers.get("Location")
        if not session_url:
            raise AdapterError("YouTube did not return an upload session URL", retryable=True)

        offset = 0
        with open(path, "rb") as fh:
            while offset < size:
                fh.seek(offset)
                data = fh.read(CHUNK)
                end = offset + len(data) - 1
                resp = self.client.put(
                    session_url,
                    headers={
                        **self._auth(),
                        "Content-Type": mime,
                        "Content-Range": f"bytes {offset}-{end}/{size}",
                    },
                    content=data,
                )
                if resp.status_code in (200, 201):
                    return resp.json()["id"]
                if resp.status_code == 308:  # chunk stored, ask for the next one
                    rng = resp.headers.get("Range")
                    offset = int(rng.split("-")[1]) + 1 if rng else 0
                    continue
                raise_for_platform(resp, "youtube")
        raise AdapterError("YouTube upload ended without a video id", retryable=True)

    def _set_thumbnail(self, video_id: str, path: str) -> None:
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        with open(path, "rb") as fh:
            resp = self.client.post(
                "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                params={"videoId": video_id},
                headers={**self._auth(), "Content-Type": mime},
                content=fh.read(),
            )
        raise_for_platform(resp, "youtube")

    # ---- reading ----------------------------------------------------------
    def get_video(self, video_id: str) -> dict[str, Any]:
        resp = self.client.get(
            f"{API_URL}/videos",
            params={"part": "status,statistics,snippet", "id": video_id},
            headers=self._auth(),
        )
        raise_for_platform(resp, "youtube")
        items = resp.json().get("items", [])
        if not items:
            raise AdapterError(f"YouTube video {video_id} not found")
        return items[0]

    def get_stats(self, platform_post_id: str) -> PostStats:
        item = self.get_video(platform_post_id)
        s = item.get("statistics", {})
        as_int = lambda k: int(s[k]) if k in s else None  # noqa: E731
        return PostStats(
            platform_post_id=platform_post_id,
            views=as_int("viewCount"),
            likes=as_int("likeCount"),
            comments=as_int("commentCount"),
            extra={"privacyStatus": item.get("status", {}).get("privacyStatus")},
        )

    # ---- moving, comments, channel numbers ----------------------------------
    def _set_status(self, video_id: str, status: dict[str, Any]) -> None:
        resp = self.client.put(
            f"{API_URL}/videos",
            params={"part": "status"},
            headers={**self._auth(), "Content-Type": "application/json"},
            content=json.dumps({"id": video_id, "status": status}),
        )
        raise_for_platform(resp, "youtube")

    def reschedule(self, platform_post_id: str, publish_at) -> None:
        current = self.get_video(platform_post_id).get("status", {})
        if current.get("privacyStatus") != "private":
            raise AdapterError("this YouTube video is already public, so it can't be rescheduled")
        self._set_status(platform_post_id, {
            "privacyStatus": "private",
            "publishAt": publish_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "selfDeclaredMadeForKids": current.get("selfDeclaredMadeForKids", False),
        })

    def unschedule(self, platform_post_id: str) -> None:
        """Keep the video private and drop its publish time. Nothing is deleted."""
        current = self.get_video(platform_post_id).get("status", {})
        self._set_status(platform_post_id, {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": current.get("selfDeclaredMadeForKids", False),
        })

    def get_account_stats(self) -> AccountStats:
        resp = self.client.get(f"{API_URL}/channels", params={"part": "statistics", "mine": "true"},
                               headers=self._auth())
        raise_for_platform(resp, "youtube")
        s = ((resp.json().get("items") or [{}])[0]).get("statistics", {})
        return AccountStats(
            followers=int(s["subscriberCount"]) if "subscriberCount" in s else None,
            extra={"views": int(s.get("viewCount", 0)), "videos": int(s.get("videoCount", 0))},
        )

    def list_comments(self, platform_post_id: str) -> list[CommentItem]:
        resp = self.client.get(
            f"{API_URL}/commentThreads",
            params={"part": "snippet", "videoId": platform_post_id, "maxResults": 50, "order": "time",
                    "textFormat": "plainText"},
            headers=self._auth(),
        )
        if resp.status_code == 403 and "commentsDisabled" in resp.text:
            return []
        raise_for_platform(resp, "youtube")
        out = []
        for item in resp.json().get("items", []):
            top = item["snippet"]["topLevelComment"]
            sn = top["snippet"]
            out.append(CommentItem(
                platform_comment_id=top["id"],
                author=sn.get("authorDisplayName"),
                body=sn.get("textDisplay") or sn.get("textOriginal"),
                commented_at=sn.get("publishedAt"),
                is_own=sn.get("authorChannelId", {}).get("value") == item["snippet"].get("channelId"),
            ))
        return out

    def reply_comment(self, platform_post_id: str, platform_comment_id: str, text: str) -> str:
        resp = self.client.post(
            f"{API_URL}/comments",
            params={"part": "snippet"},
            headers={**self._auth(), "Content-Type": "application/json"},
            content=json.dumps({"snippet": {"parentId": platform_comment_id, "textOriginal": text}}),
        )
        raise_for_platform(resp, "youtube")
        return resp.json()["id"]
