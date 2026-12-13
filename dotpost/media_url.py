"""Check whether a URL serves the media file itself.

Instagram fetches media from a public URL with a plain GET, so a link that
returns an HTML page (a Google Drive preview or virus-scan page) fails. Run
`python -m scripts.test_post probe-url URL` to test a link before relying on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

_DRIVE_ID = re.compile(r"/file/d/([A-Za-z0-9_-]{10,})")


def drive_file_id(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.hostname not in {"drive.google.com", "docs.google.com"}:
        return None
    m = _DRIVE_ID.search(parsed.path)
    if m:
        return m.group(1)
    ids = parse_qs(parsed.query).get("id")
    return ids[0] if ids else None


def drive_direct_url(url: str) -> str:
    """Turn a Drive share link into the direct download form. Other URLs pass through."""
    fid = drive_file_id(url)
    if not fid:
        return url
    return f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"


@dataclass
class ProbeResult:
    url: str
    final_url: str
    status_code: int
    content_type: str
    content_length: int | None
    is_media: bool
    note: str


def probe_media_url(url: str, client: httpx.Client | None = None) -> ProbeResult:
    """GET the first bytes the way a fetcher would, without cookies or a browser."""
    client = client or httpx.Client(timeout=30.0)
    with client.stream(
        "GET", url, follow_redirects=True, headers={"Range": "bytes=0-1023", "User-Agent": "curl/8"}
    ) as r:
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        length = r.headers.get("content-length")
        if r.status_code == 206 and "content-range" in r.headers:
            total = r.headers["content-range"].rsplit("/", 1)[-1]
            length = total if total.isdigit() else length
        head = next(r.iter_bytes(), b"")[:1024]
    is_media = r.status_code in (200, 206) and (
        ctype.startswith(("video/", "image/")) or ctype == "application/octet-stream"
    )
    looks_html = head.lstrip()[:15].lower().startswith((b"<!doctype", b"<html"))
    if looks_html:
        is_media = False
    if is_media:
        note = "Serves the file directly, so Instagram should be able to fetch it."
    elif looks_html or ctype == "text/html":
        note = "Returns a web page, not the file. Instagram will fail to fetch this link."
    else:
        note = f"Unexpected response ({r.status_code}, {ctype or 'no content type'})."
    return ProbeResult(
        url=url,
        final_url=str(r.url),
        status_code=r.status_code,
        content_type=ctype,
        content_length=int(length) if length and str(length).isdigit() else None,
        is_media=is_media,
        note=note,
    )
