"""X (Twitter) API v2 adapter. Written and tested with mocks; switched off by default.

X charges per call (checked 13 Dec 2026 at docs.x.com pricing): about $0.015 per
post and $0.20 per post that contains a URL. So by default a link in the main
post is moved into a reply, and every post's cost is estimated and recorded.

Credentials: {"client_id", "client_secret"?, "refresh_token", "access_token"?, "expires_at"?}
from scripts/x_auth.py (OAuth 2.0 with PKCE, scopes tweet.read tweet.write
users.read media.write offline.access).
"""

from __future__ import annotations

import base64
import mimetypes
import os
import re
import time
from typing import Any

from .base import (
    Adapter,
    AdapterError,
    Platform,
    PostRequest,
    PostResult,
    PostStats,
    raise_for_platform,
)

API = "https://api.x.com/2"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
COST_POST = 0.015
COST_POST_WITH_URL = 0.20
COST_READ = 0.005
URL_RE = re.compile(r"https?://\S+")
MAX_CHARS = 280
MEDIA_CHUNK = 4 * 1024 * 1024


class XAdapter(Adapter):
    platform = Platform.X

    def access_token(self) -> str:
        c = self.credentials
        if c.get("access_token") and float(c.get("expires_at", 0)) - 60 > time.time():
            return c["access_token"]
        if not c.get("refresh_token") or not c.get("client_id"):
            raise AdapterError("X credentials are missing; run scripts/x_auth.py")
        headers = {}
        data = {"grant_type": "refresh_token", "refresh_token": c["refresh_token"], "client_id": c["client_id"]}
        if c.get("client_secret"):  # confidential client
            basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
            headers["Authorization"] = f"Basic {basic}"
        resp = self.client.post(TOKEN_URL, data=data, headers=headers)
        raise_for_platform(resp, "x")
        tok = resp.json()
        c["access_token"] = tok["access_token"]
        c["expires_at"] = time.time() + int(tok.get("expires_in", 7200))
        if tok.get("refresh_token"):  # X rotates refresh tokens
            c["refresh_token"] = tok["refresh_token"]
        self.credentials_changed = True
        return c["access_token"]

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token()}"}

    # ---- planning ---------------------------------------------------------
    def split_links(self, req: PostRequest) -> tuple[str, str | None]:
        """Return (main text, reply text). Links go to the reply unless told otherwise."""
        if not req.options.get("move_links_to_reply", True):
            return req.text, req.first_comment
        links = URL_RE.findall(req.text)
        if not links:
            return req.text, req.first_comment
        main = re.sub(r"\s{2,}", " ", URL_RE.sub("", req.text)).strip()
        reply = " ".join(links)
        if req.first_comment:
            reply = f"{req.first_comment} {reply}"
        return main, reply

    def _parts(self, req: PostRequest) -> list[str]:
        main, reply = self.split_links(req)
        parts = [main, *req.thread]
        if reply:
            parts.append(reply)
        return parts

    def estimate_cost_usd(self, req: PostRequest) -> float:
        return round(
            sum(COST_POST_WITH_URL if URL_RE.search(p) else COST_POST for p in self._parts(req)), 4
        )

    def validate(self, req: PostRequest) -> list[str]:
        problems = []
        parts = self._parts(req)
        if not parts[0].strip() and not req.media:
            problems.append("X post is empty")
        for i, p in enumerate(parts):
            # X counts every URL as 23 characters
            length = len(URL_RE.sub("x" * 23, p))
            if length > MAX_CHARS and not req.options.get("long_post"):
                problems.append(f"X post part {i + 1} is {length} characters (limit {MAX_CHARS})")
        if len(req.media) > 4:
            problems.append("X allows at most 4 media items")
        if req.publish_at is not None:
            pass  # DotPost's scheduler posts at the time; X has no scheduled-post API here
        return problems

    # ---- posting ----------------------------------------------------------
    def _create(self, text: str, reply_to: str | None, media_ids: list[str]) -> str:
        body: dict[str, Any] = {"text": text}
        if reply_to:
            body["reply"] = {"in_reply_to_tweet_id": reply_to}
        if media_ids:
            body["media"] = {"media_ids": media_ids}
        resp = self.client.post(f"{API}/tweets", json=body, headers=self._auth())
        raise_for_platform(resp, "x")
        return resp.json()["data"]["id"]

    def upload_media(self, path: str, mime: str | None = None) -> str:
        mime = mime or mimetypes.guess_type(path)[0] or "video/mp4"
        size = os.path.getsize(path)
        category = "tweet_video" if mime.startswith("video/") else "tweet_image"
        init = self.client.post(
            f"{API}/media/upload/initialize",
            json={"media_type": mime, "total_bytes": size, "media_category": category},
            headers=self._auth(),
        )
        raise_for_platform(init, "x")
        media_id = init.json()["data"]["id"]
        with open(path, "rb") as fh:
            index = 0
            while chunk := fh.read(MEDIA_CHUNK):
                r = self.client.post(
                    f"{API}/media/upload/{media_id}/append",
                    data={"segment_index": str(index)},
                    files={"media": ("chunk", chunk, "application/octet-stream")},
                    headers=self._auth(),
                )
                raise_for_platform(r, "x")
                index += 1
        fin = self.client.post(f"{API}/media/upload/{media_id}/finalize", headers=self._auth())
        raise_for_platform(fin, "x")
        info = fin.json().get("data", {}).get("processing_info")
        deadline = time.monotonic() + 300
        while info and info.get("state") in ("pending", "in_progress"):
            if time.monotonic() > deadline:
                raise AdapterError("X media still processing", retryable=True)
            time.sleep(int(info.get("check_after_secs", 5)))
            st = self.client.get(
                f"{API}/media/upload", params={"media_id": media_id, "command": "STATUS"}, headers=self._auth()
            )
            raise_for_platform(st, "x")
            info = st.json().get("data", {}).get("processing_info")
        if info and info.get("state") == "failed":
            raise AdapterError(f"X could not process the media: {info}")
        return media_id

    def publish(self, req: PostRequest) -> PostResult:
        problems = self.validate(req)
        if problems:
            raise AdapterError("; ".join(problems))
        for m in req.media:
            if not m.path:
                raise AdapterError("X media must be a local file for upload")
        media_ids = [self.upload_media(m.path, m.mime_type) for m in req.media]
        parts = self._parts(req)
        first = self._create(parts[0], None, media_ids)
        ids, prev = [first], first
        for text in parts[1:]:
            prev = self._create(text, prev, [])
            ids.append(prev)
        return PostResult(
            platform_post_id=first,
            url=f"https://x.com/i/status/{first}",
            status="posted",
            cost_usd=self.estimate_cost_usd(req),
            extra={"thread_ids": ids},
        )

    def get_stats(self, platform_post_id: str) -> PostStats:
        resp = self.client.get(
            f"{API}/tweets/{platform_post_id}",
            params={"tweet.fields": "public_metrics"},
            headers=self._auth(),
        )
        raise_for_platform(resp, "x")
        m = resp.json().get("data", {}).get("public_metrics", {})
        return PostStats(
            platform_post_id=platform_post_id,
            views=m.get("impression_count"),
            likes=m.get("like_count"),
            comments=m.get("reply_count"),
            shares=(m.get("retweet_count") or 0) + (m.get("quote_count") or 0),
            saves=m.get("bookmark_count"),
            extra={"cost_usd": COST_READ},
        )
