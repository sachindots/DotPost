"""LinkedIn adapter for posts on SacD's own profile (Posts API, w_member_social).

Credentials: {"access_token", "author_urn": "urn:li:person:...", "expires_at"?,
"api_version"?} from scripts/linkedin_auth.py. LinkedIn member tokens last about
60 days and most apps get no refresh token, so DotPost alerts before expiry.

Personal post analytics need LinkedIn's Community Management API, which is only
granted to registered organisations, so get_stats reports "not available".
"""

from __future__ import annotations

import mimetypes
import os
import re
import time
from typing import Any
from urllib.parse import quote

from .base import (
    Adapter,
    AdapterError,
    NotSupported,
    Platform,
    PostRequest,
    PostResult,
    PostStats,
    raise_for_platform,
)

REST = "https://api.linkedin.com/rest"
DEFAULT_VERSION = "202510"  # LinkedIn retires versions after about a year; set api_version to move on
MAX_CHARS = 3000
_RESERVED = re.compile(r"([\\|{}@\[\]()<>*_~])")
_HASHTAG = re.compile(r"#(\w+)")


def to_little_text(text: str) -> str:
    """LinkedIn's commentary format: escape reserved characters, keep #hashtags."""
    out, last = [], 0
    for m in _HASHTAG.finditer(text):
        out.append(_RESERVED.sub(r"\\\1", text[last:m.start()]))
        out.append("{hashtag|\\#|" + m.group(1) + "}")
        last = m.end()
    out.append(_RESERVED.sub(r"\\\1", text[last:]))
    return "".join(out)


class LinkedInAdapter(Adapter):
    platform = Platform.LINKEDIN

    def _headers(self, json_body: bool = True) -> dict[str, str]:
        c = self.credentials
        if not c.get("access_token") or not c.get("author_urn"):
            raise AdapterError("LinkedIn credentials are missing; run scripts/linkedin_auth.py")
        if c.get("expires_at") and float(c["expires_at"]) < time.time():
            raise AdapterError("LinkedIn sign-in has expired (they last about 60 days); "
                               "run scripts/linkedin_auth.py again")
        h = {
            "Authorization": f"Bearer {c['access_token']}",
            "LinkedIn-Version": str(c.get("api_version") or DEFAULT_VERSION),
            "X-Restli-Protocol-Version": "2.0.0",
        }
        if json_body:
            h["Content-Type"] = "application/json"
        return h

    def validate(self, req: PostRequest) -> list[str]:
        problems = []
        if not req.text.strip() and not req.media:
            problems.append("LinkedIn needs text or media")
        if len(req.text) > MAX_CHARS:
            problems.append(f"LinkedIn posts are limited to {MAX_CHARS} characters")
        videos = [m for m in req.media if m.kind == "video"]
        if videos and len(req.media) > 1:
            problems.append("LinkedIn takes one video, or images without a video")
        if len(req.media) > 20:
            problems.append("LinkedIn takes at most 20 images")
        for m in req.media:
            if not m.path:
                problems.append("LinkedIn media must be a local file for upload")
                break
        if req.publish_at is not None:
            pass  # DotPost's own schedule posts it at the time; LinkedIn has no API scheduling
        return problems

    # ---- uploads ----------------------------------------------------------
    def _upload_image(self, path: str) -> str:
        resp = self.client.post(f"{REST}/images", params={"action": "initializeUpload"},
                                headers=self._headers(),
                                json={"initializeUploadRequest": {"owner": self.credentials["author_urn"]}})
        raise_for_platform(resp, "linkedin")
        value = resp.json()["value"]
        with open(path, "rb") as fh:
            put = self.client.put(value["uploadUrl"], content=fh.read(),
                                  headers={"Authorization": self._headers()["Authorization"],
                                           "Content-Type": mimetypes.guess_type(path)[0] or "image/jpeg"})
        raise_for_platform(put, "linkedin (image upload)")
        return value["image"]

    def _upload_video(self, path: str) -> str:
        size = os.path.getsize(path)
        resp = self.client.post(f"{REST}/videos", params={"action": "initializeUpload"},
                                headers=self._headers(),
                                json={"initializeUploadRequest": {
                                    "owner": self.credentials["author_urn"], "fileSizeBytes": size,
                                    "uploadCaptions": False, "uploadThumbnail": False}})
        raise_for_platform(resp, "linkedin")
        value = resp.json()["value"]
        etags = []
        with open(path, "rb") as fh:
            for part in value["uploadInstructions"]:
                fh.seek(part["firstByte"])
                data = fh.read(part["lastByte"] - part["firstByte"] + 1)
                put = self.client.put(part["uploadUrl"], content=data,
                                      headers={"Content-Type": "application/octet-stream"})
                raise_for_platform(put, "linkedin (video upload)")
                etags.append(put.headers.get("etag", "").strip('"'))
        fin = self.client.post(f"{REST}/videos", params={"action": "finalizeUpload"},
                               headers=self._headers(),
                               json={"finalizeUploadRequest": {"video": value["video"],
                                                               "uploadToken": value.get("uploadToken", ""),
                                                               "uploadedPartIds": etags}})
        raise_for_platform(fin, "linkedin")
        return value["video"]

    # ---- posting ----------------------------------------------------------
    def publish(self, req: PostRequest) -> PostResult:
        problems = self.validate(req)
        if problems:
            raise AdapterError("; ".join(problems))
        body: dict[str, Any] = {
            "author": self.credentials["author_urn"],
            "commentary": to_little_text(req.text),
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if req.media:
            if req.media[0].kind == "video":
                body["content"] = {"media": {"id": self._upload_video(req.media[0].path),
                                             "title": req.options.get("title", "")}}
            elif len(req.media) == 1:
                body["content"] = {"media": {"id": self._upload_image(req.media[0].path)}}
            else:
                body["content"] = {"multiImage": {"images": [
                    {"id": self._upload_image(m.path)} for m in req.media]}}
        resp = self.client.post(f"{REST}/posts", headers=self._headers(), json=body)
        raise_for_platform(resp, "linkedin")
        urn = resp.headers.get("x-restli-id") or resp.headers.get("x-linkedin-id") or ""
        if not urn:
            raise AdapterError("LinkedIn accepted the post but returned no id")
        extra: dict[str, Any] = {}
        if req.first_comment:
            try:
                c = self.client.post(f"{REST}/socialActions/{quote(urn, safe='')}/comments",
                                     headers=self._headers(),
                                     json={"actor": self.credentials["author_urn"], "object": urn,
                                           "message": {"text": req.first_comment}})
                raise_for_platform(c, "linkedin")
            except AdapterError as exc:
                extra["first_comment_error"] = str(exc)
        return PostResult(platform_post_id=urn, url=f"https://www.linkedin.com/feed/update/{urn}/",
                          status="posted", extra=extra)

    def get_stats(self, platform_post_id: str) -> PostStats:
        raise NotSupported("LinkedIn post numbers for personal profiles need the Community Management "
                           "API, which LinkedIn gives only to registered organisations")
