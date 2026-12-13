"""Turn a post's media list into files and links the platforms can take.

- A Drive file is downloaded with SacD's Drive sign-in to a temporary file.
- Instagram uploads local videos directly (resumable upload), so no public link
  is needed. Instagram images still need a link, so a local image is put in a
  private Supabase Storage bucket and passed as a one-hour signed link, which is
  deleted after posting.
- Every temporary file and object is cleaned up afterwards.
"""

from __future__ import annotations

import mimetypes
import os
import uuid
from dataclasses import replace
from typing import Any, Callable

import httpx

from .adapters import MediaRef, PostRequest
from .connections import get_connection, save_connection
from .crypto import TokenCipher
from .drive import Drive
from .store import Store

BUCKET = "media"


class SupabaseStorage:
    """Just enough of Supabase Storage for short-lived Instagram image links."""

    def __init__(self, url: str, service_key: str, client: httpx.Client | None = None):
        self.base = f"{url.rstrip('/')}/storage/v1"
        self.client = client or httpx.Client(timeout=120.0)
        self.headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}
        self._bucket_ready = False

    def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        r = self.client.get(f"{self.base}/bucket/{BUCKET}", headers=self.headers)
        if r.status_code != 200:
            c = self.client.post(f"{self.base}/bucket", headers=self.headers,
                                 json={"id": BUCKET, "name": BUCKET, "public": False})
            if not c.is_success and "already exists" not in c.text:
                raise RuntimeError(f"could not create the storage bucket: {c.status_code} {c.text[:200]}")
        self._bucket_ready = True

    def put_signed(self, path: str, expires_in: int = 3600) -> tuple[str, str]:
        """Upload a file and return (object key, signed URL)."""
        self._ensure_bucket()
        key = f"tmp/{uuid.uuid4().hex}{os.path.splitext(path)[1]}"
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as fh:
            r = self.client.post(f"{self.base}/object/{BUCKET}/{key}", content=fh.read(),
                                 headers={**self.headers, "Content-Type": mime})
        if not r.is_success:
            raise RuntimeError(f"storage upload failed: {r.status_code} {r.text[:200]}")
        s = self.client.post(f"{self.base}/object/sign/{BUCKET}/{key}", headers=self.headers,
                             json={"expiresIn": expires_in})
        if not s.is_success:
            raise RuntimeError(f"storage signing failed: {s.status_code} {s.text[:200]}")
        signed = s.json().get("signedURL") or s.json().get("signedUrl")
        return key, f"{self.base}{signed}" if signed.startswith("/") else signed

    def delete(self, key: str) -> None:
        self.client.request("DELETE", f"{self.base}/object/{BUCKET}", headers=self.headers,
                            json={"prefixes": [key]})


class MediaResolver:
    def __init__(self, store: Store, cipher: TokenCipher, *, storage: SupabaseStorage | None = None,
                 drive_factory: Callable[[dict[str, Any]], Drive] = Drive):
        self.store, self.cipher, self.storage = store, cipher, storage
        self.drive_factory = drive_factory
        self._drive: Drive | None = None
        self._downloads: dict[str, str] = {}  # drive id -> temp path, reused across targets
        self._objects: list[str] = []

    def _get_drive(self) -> Drive:
        if self._drive is None:
            creds = get_connection(self.store, self.cipher, "google_drive")
            if not creds:
                raise RuntimeError("Google Drive is not connected; run scripts/drive_auth.py")
            self._drive = self.drive_factory(creds)
        return self._drive

    def _local(self, m: MediaRef) -> MediaRef:
        if m.path or not m.drive_file_id:
            return m
        if m.drive_file_id not in self._downloads:
            suffix = mimetypes.guess_extension(m.mime_type or "") or (".mp4" if m.kind == "video" else ".jpg")
            self._downloads[m.drive_file_id] = self._get_drive().download(m.drive_file_id, suffix)
        return replace(m, path=self._downloads[m.drive_file_id])

    def prepare(self, platform: str, req: PostRequest) -> PostRequest:
        media = []
        options = dict(req.options)
        for m in req.media:
            if platform == "instagram" and m.url:
                media.append(m)  # Meta fetches public links itself
                continue
            local = self._local(m) if (m.drive_file_id or not m.url) else m
            if platform == "instagram" and local.path:
                if local.kind == "video":
                    options["resumable"] = True
                    media.append(replace(local, url=None))
                else:
                    if not self.storage:
                        raise RuntimeError("Instagram images need Supabase Storage for a short-lived link")
                    key, url = self.storage.put_signed(local.path)
                    self._objects.append(key)
                    media.append(replace(local, url=url))
                continue
            media.append(local)
        if req.options.get("thumbnail_drive_id") and not req.options.get("thumbnail_path"):
            thumb = self._local(MediaRef(kind="image", drive_file_id=req.options["thumbnail_drive_id"]))
            options["thumbnail_path"] = thumb.path
        return replace(req, media=media, options=options)

    def cleanup(self) -> None:
        for path in self._downloads.values():
            try:
                os.unlink(path)
            except OSError:
                pass
        self._downloads.clear()
        for key in self._objects:
            try:
                self.storage.delete(key)
            except Exception:  # noqa: BLE001 - leftover temp objects are harmless
                pass
        self._objects.clear()
        if self._drive and self._drive.credentials_changed:
            save_connection(self.store, self.cipher, "google_drive", self._drive.credentials)
