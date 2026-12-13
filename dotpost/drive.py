"""Google Drive storage for videos and images waiting to be posted.

The laptop helper uploads finished cuts to a Drive folder. The posting job
downloads a file with SacD's own Drive sign-in into a temporary file, then
uploads it to the platform. Nothing needs to be public, which avoids
Instagram's trouble fetching Drive share links.

Credentials (connection "google_drive"): {"client_id", "client_secret",
"refresh_token"} from scripts/drive_auth.py, with the drive.file scope, which
only reaches files DotPost itself created.
"""

from __future__ import annotations

import json
import mimetypes
import os
import tempfile
import time
from typing import Any

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
SCOPES = ["https://www.googleapis.com/auth/drive.file"]
CHUNK = 8 * 1024 * 1024


class DriveError(Exception):
    pass


class Drive:
    def __init__(self, credentials: dict[str, Any], client: httpx.Client | None = None):
        self.credentials = dict(credentials)
        self.client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0))
        self.credentials_changed = False

    def access_token(self) -> str:
        c = self.credentials
        if c.get("access_token") and float(c.get("expires_at", 0)) - 60 > time.time():
            return c["access_token"]
        for key in ("client_id", "client_secret", "refresh_token"):
            if not c.get(key):
                raise DriveError(f"Drive credentials are missing {key}; run scripts/drive_auth.py")
        resp = self.client.post(TOKEN_URL, data={
            "client_id": c["client_id"], "client_secret": c["client_secret"],
            "refresh_token": c["refresh_token"], "grant_type": "refresh_token"})
        if not resp.is_success:
            raise DriveError(f"Drive sign-in was refused ({resp.status_code}); run scripts/drive_auth.py again")
        data = resp.json()
        c["access_token"] = data["access_token"]
        c["expires_at"] = time.time() + int(data.get("expires_in", 3600))
        self.credentials_changed = True
        return c["access_token"]

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token()}"}

    def upload(self, path: str, *, name: str | None = None, folder_id: str | None = None,
               mime_type: str | None = None) -> dict[str, Any]:
        """Resumable upload. Returns {"id", "name", "mimeType", "size"}."""
        size = os.path.getsize(path)
        mime = mime_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        meta: dict[str, Any] = {"name": name or os.path.basename(path)}
        if folder_id:
            meta["parents"] = [folder_id]
        start = self.client.post(UPLOAD, params={"uploadType": "resumable", "fields": "id,name,mimeType,size"},
                                 headers={**self._auth(), "Content-Type": "application/json; charset=UTF-8",
                                          "X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size)},
                                 content=json.dumps(meta))
        if not start.is_success or "Location" not in start.headers:
            raise DriveError(f"Drive upload could not start ({start.status_code}): {start.text[:200]}")
        session = start.headers["Location"]
        offset = 0
        with open(path, "rb") as fh:
            while True:
                fh.seek(offset)
                data = fh.read(CHUNK)
                end = offset + len(data) - 1
                resp = self.client.put(session, content=data, headers={
                    "Content-Range": f"bytes {offset}-{end}/{size}" if data else f"bytes */{size}"})
                if resp.status_code in (200, 201):
                    return resp.json()
                if resp.status_code == 308:
                    rng = resp.headers.get("Range")
                    offset = int(rng.split("-")[1]) + 1 if rng else 0
                    continue
                raise DriveError(f"Drive upload failed ({resp.status_code}): {resp.text[:200]}")

    def download(self, file_id: str, suffix: str = "") -> str:
        """Download to a temporary file and return its path. The caller deletes it."""
        fd, tmp = tempfile.mkstemp(suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as fh, self.client.stream(
                    "GET", f"{API}/files/{file_id}", params={"alt": "media"},
                    headers=self._auth(), follow_redirects=True) as r:
                if not r.is_success:
                    raise DriveError(f"Drive download of {file_id} failed ({r.status_code})")
                for chunk in r.iter_bytes():
                    fh.write(chunk)
        except Exception:
            os.unlink(tmp)
            raise
        return tmp

    def delete(self, file_id: str) -> None:
        resp = self.client.delete(f"{API}/files/{file_id}", headers=self._auth())
        if resp.status_code not in (200, 204, 404):
            raise DriveError(f"Drive delete failed ({resp.status_code})")
