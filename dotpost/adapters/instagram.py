"""Instagram Graph API adapter (Instagram API with Facebook Login).

Credentials: {"access_token", "ig_user_id", "page_id"?} from scripts/instagram_auth.py.
Publishing is two steps: create a media container, wait until Meta has fetched
and processed the media, then publish the container.

Media sources, tried in this order by the caller:
  1. MediaRef.url: a public URL that serves the file (Meta fetches it with curl).
  2. MediaRef.path with options["resumable"]=True: upload the local file to
     rupload.facebook.com (no public hosting needed).
"""

from __future__ import annotations

import os
import re
import time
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

GRAPH = "https://graph.facebook.com"
RUPLOAD = "https://rupload.facebook.com/ig-api-upload"
HASHTAG = re.compile(r"(?<!\w)#\w+")


class InstagramAdapter(Adapter):
    platform = Platform.INSTAGRAM

    def __init__(self, credentials, client=None, *, graph_version: str = "v23.0",
                 poll_interval: float = 5.0, poll_timeout: float = 600.0):
        super().__init__(credentials, client)
        self.version = graph_version
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout

    @property
    def base(self) -> str:
        return f"{GRAPH}/{self.version}"

    def _token(self) -> str:
        tok = self.credentials.get("access_token")
        if not tok:
            raise AdapterError("Instagram credentials are missing access_token; run scripts/instagram_auth.py")
        return tok

    def _ig(self) -> str:
        ig = self.credentials.get("ig_user_id")
        if not ig:
            raise AdapterError("Instagram credentials are missing ig_user_id")
        return ig

    def _post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        resp = self.client.post(f"{self.base}/{path}", data={**data, "access_token": self._token()})
        raise_for_platform(resp, "instagram")
        return resp.json()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self.client.get(
            f"{self.base}/{path}", params={**(params or {}), "access_token": self._token()}
        )
        raise_for_platform(resp, "instagram")
        return resp.json()

    # ---- checks -----------------------------------------------------------
    def validate(self, req: PostRequest) -> list[str]:
        problems = []
        if not req.media:
            problems.append("Instagram needs at least one image or video")
        if len(req.media) > 10:
            problems.append("Instagram carousels hold at most 10 items")
        if len(req.text) > 2200:
            problems.append("Instagram captions are limited to 2200 characters")
        if len(HASHTAG.findall(req.text)) > 30:
            problems.append("Instagram allows at most 30 hashtags")
        for m in req.media:
            if not m.url and not (m.path and req.options.get("resumable") and m.kind == "video"):
                problems.append(
                    "each Instagram item needs a public URL (or a local video with resumable=True)"
                )
                break
        return problems

    def publishing_quota(self) -> dict[str, Any]:
        """How many API posts are used in the last 24 hours."""
        data = self._get(f"{self._ig()}/content_publishing_limit", {"fields": "quota_usage,config"})
        return (data.get("data") or [{}])[0]

    # ---- containers -------------------------------------------------------
    def _container(self, item, caption: str | None, *, carousel_item: bool, req: PostRequest) -> str:
        data: dict[str, Any] = {}
        if caption is not None:
            data["caption"] = caption
        if carousel_item:
            data["is_carousel_item"] = "true"
        if item.kind == "video":
            data["media_type"] = "VIDEO" if carousel_item else "REELS"
            if not carousel_item:
                data["share_to_feed"] = "true" if req.options.get("share_to_feed", True) else "false"
                if req.options.get("cover_url"):
                    data["cover_url"] = req.options["cover_url"]
            if item.url:
                data["video_url"] = item.url
            else:
                data["upload_type"] = "resumable"
        else:
            data["image_url"] = item.url
        cid = self._post(f"{self._ig()}/media", data)["id"]
        if item.kind == "video" and not item.url:
            self._resumable_upload(cid, item.path)
        return cid

    def _resumable_upload(self, container_id: str, path: str) -> None:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            resp = self.client.post(
                f"{RUPLOAD}/{self.version}/{container_id}",
                headers={
                    "Authorization": f"OAuth {self._token()}",
                    "offset": "0",
                    "file_size": str(size),
                },
                content=fh.read(),
                timeout=httpx.Timeout(600.0, connect=15.0),
            )
        raise_for_platform(resp, "instagram (upload)")

    def wait_until_ready(self, container_id: str) -> None:
        deadline = time.monotonic() + self.poll_timeout
        while True:
            data = self._get(container_id, {"fields": "status_code,status"})
            code = data.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise AdapterError(
                    f"Instagram could not process the media ({code}): {data.get('status', '')}",
                    retryable=False,
                )
            if time.monotonic() > deadline:
                raise AdapterError("Instagram media was still processing after the wait", retryable=True)
            time.sleep(self.poll_interval)

    # ---- publish ----------------------------------------------------------
    def publish(self, req: PostRequest) -> PostResult:
        problems = self.validate(req)
        if problems:
            raise AdapterError("; ".join(problems))
        if len(req.media) == 1:
            cid = self._container(req.media[0], req.text, carousel_item=False, req=req)
            self.wait_until_ready(cid)
        else:
            children = [self._container(m, None, carousel_item=True, req=req) for m in req.media]
            for child in children:
                self.wait_until_ready(child)
            cid = self._post(
                f"{self._ig()}/media",
                {"media_type": "CAROUSEL", "children": ",".join(children), "caption": req.text},
            )["id"]
            self.wait_until_ready(cid)
        media_id = self._post(f"{self._ig()}/media_publish", {"creation_id": cid})["id"]
        permalink = None
        try:
            permalink = self._get(media_id, {"fields": "permalink"}).get("permalink")
        except AdapterError:
            pass
        extra: dict[str, Any] = {"container_id": cid}
        if req.first_comment:
            try:
                extra["first_comment_id"] = self._post(
                    f"{media_id}/comments", {"message": req.first_comment}
                )["id"]
            except AdapterError as exc:  # the post itself went out; report, don't fail it
                extra["first_comment_error"] = str(exc)
        return PostResult(platform_post_id=media_id, url=permalink, status="posted", extra=extra)

    # ---- reading ----------------------------------------------------------
    def get_stats(self, platform_post_id: str) -> PostStats:
        fields = self._get(platform_post_id, {"fields": "like_count,comments_count,media_product_type"})
        stats = PostStats(
            platform_post_id=platform_post_id,
            likes=fields.get("like_count"),
            comments=fields.get("comments_count"),
        )
        try:
            ins = self._get(f"{platform_post_id}/insights", {"metric": "views,reach,shares,saved"})
            values = {m["name"]: (m.get("values") or [{}])[0].get("value") for m in ins.get("data", [])}
            stats.views, stats.shares, stats.saves = values.get("views"), values.get("shares"), values.get("saved")
            stats.extra["reach"] = values.get("reach")
        except AdapterError as exc:  # insights need instagram_manage_insights
            stats.extra["insights_error"] = str(exc)
        return stats

    # ---- comments and account numbers --------------------------------------
    def get_account_stats(self) -> AccountStats:
        data = self._get(self._ig(), {"fields": "followers_count,media_count,username"})
        return AccountStats(followers=data.get("followers_count"),
                            extra={"media_count": data.get("media_count")})

    def list_comments(self, platform_post_id: str) -> list[CommentItem]:
        data = self._get(f"{platform_post_id}/comments", {"fields": "id,text,username,timestamp", "limit": 50})
        me = self.credentials.get("username")
        return [
            CommentItem(platform_comment_id=c["id"], author=c.get("username"), body=c.get("text"),
                        commented_at=c.get("timestamp"), is_own=bool(me and c.get("username") == me))
            for c in data.get("data", [])
        ]

    def reply_comment(self, platform_post_id: str, platform_comment_id: str, text: str) -> str:
        return self._post(f"{platform_comment_id}/replies", {"message": text})["id"]
