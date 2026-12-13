"""The laptop helper: watches SacD's video folder and makes the clips.

    python -m dotpost.helper watch     # keep running (checks every 30 seconds)
    python -m dotpost.helper once      # one pass, then exit

What it does each pass:
1. New files in DOTPOST_MEDIA_FOLDER (videos and images) are copied to SacD's
   Google Drive and listed in DotPost. A file is picked up once its size has
   stopped changing, so half-exported videos are left alone.
   - landscape or longer than 3 minutes: a "long" video, ready to cut;
   - vertical and up to 3 minutes: ready as a YouTube Short and an Instagram Reel;
   - images: ready for posts and covers.
2. Cuts the agent asked for (status cut_requested) are made with ffmpeg:
   Shorts and Reels as 1080x1920 vertical, X and LinkedIn clips keep their shape.
   Each finished clip goes to Drive and is marked ready.

Needs ffmpeg and ffprobe on the laptop, and Google Drive connected
(scripts/drive_auth.py). Nothing here posts anything.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from . import activity
from .connections import get_connection, save_connection
from .crypto import TokenCipher
from .drive import Drive
from .notify import Notifier
from .store import Store

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
SHORT_MAX_S = 180
# longest clip per kind, in seconds, when no end time is given
CUT_LIMIT = {"short": 60, "reel": 90, "x_clip": 140, "linkedin_clip": 600}
VERTICAL = {"short", "reel"}
STATE_FILE = ".dotpost-helper.json"


def probe(path: str) -> dict[str, Any]:
    """Duration, width and height of a video (rotation taken into account)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    data = json.loads(out or "{}")
    stream = (data.get("streams") or [{}])[0]
    w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
    rotation = 0
    for sd in stream.get("side_data_list") or []:
        rotation = int(sd.get("rotation") or 0)
    if abs(rotation) in (90, 270):
        w, h = h, w
    return {"duration_s": float((data.get("format") or {}).get("duration") or 0), "width": w, "height": h}


def cut_command(src: str, dst: str, kind: str, start_s: float | None, end_s: float | None,
                duration_s: float) -> list[str]:
    start = max(0.0, float(start_s or 0))
    end = float(end_s) if end_s else start + CUT_LIMIT[kind]
    end = min(end, duration_s or end, start + CUT_LIMIT[kind])
    if end <= start:
        raise ValueError(f"nothing to cut between {start}s and {end}s")
    if kind in VERTICAL:
        vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1")
    else:
        vf = "scale='min(1920,iw)':-2,setsar=1"
    return ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", src, "-t", f"{end - start:.3f}",
            "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", dst]


class Helper:
    def __init__(self, store: Store, cipher: TokenCipher, notifier: Notifier, folder: str, *,
                 drive_folder_id: str | None = None, drive_factory: Callable = Drive,
                 prober: Callable[[str], dict] = probe, runner: Callable[[list[str]], Any] | None = None):
        self.store = store
        self.cipher = cipher
        self.notifier = notifier
        self.folder = Path(folder).expanduser()
        self.drive_folder_id = drive_folder_id or None
        self.drive_factory = drive_factory
        self.prober = prober
        self.runner = runner or (lambda cmd: subprocess.run(cmd, check=True, capture_output=True))
        self.state_path = self.folder / STATE_FILE
        self._drive = None
        self._sizes: dict[str, int] = {}

    # ---- Drive -------------------------------------------------------------------
    def drive(self):
        if self._drive is None:
            creds = get_connection(self.store, self.cipher, "google_drive")
            if not creds:
                raise SystemExit("Google Drive is not connected. Run: python -m scripts.drive_auth")
            self._drive = self.drive_factory(creds)
        return self._drive

    def _save_drive(self) -> None:
        if self._drive is not None and getattr(self._drive, "credentials_changed", False):
            save_connection(self.store, self.cipher, "google_drive", self._drive.credentials)
            self._drive.credentials_changed = False

    # ---- watched folder -------------------------------------------------------------
    def _seen(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {}

    def scan(self) -> list[dict[str, Any]]:
        """Add files whose size stayed the same since the last pass."""
        if not self.folder.is_dir():
            raise SystemExit(f"Media folder not found: {self.folder}")
        seen = self._seen()
        added = []
        for path in sorted(self.folder.iterdir()):
            ext = path.suffix.lower()
            if not path.is_file() or path.name.startswith(".") or ext not in VIDEO_EXT | IMAGE_EXT:
                continue
            key = str(path)
            size = path.stat().st_size
            stamp = f"{size}:{int(path.stat().st_mtime)}"
            if seen.get(key) == stamp:
                continue
            if self._sizes.get(key) != size or size == 0:
                self._sizes[key] = size  # still being written, or first look
                continue
            added.extend(self._add(path, ext))
            seen[key] = stamp
            self.state_path.write_text(json.dumps(seen, indent=1))
        self._save_drive()
        return added

    def _add(self, path: Path, ext: str) -> list[dict[str, Any]]:
        title = path.stem.replace("_", " ").replace("-", " ").strip()
        fields: dict[str, Any] = {"source_path": str(path), "size_bytes": path.stat().st_size, "title": title}
        if ext in IMAGE_EXT:
            kinds = ["image"]
            fields["mime_type"] = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
        else:
            info = self.prober(str(path))
            fields["duration_s"] = round(info["duration_s"], 2)
            fields["mime_type"] = "video/mp4" if ext in (".mp4", ".m4v") else None
            vertical = info["height"] > info["width"]
            kinds = ["short", "reel"] if vertical and info["duration_s"] <= SHORT_MAX_S else ["long"]
        up = self.drive().upload(str(path), folder_id=self.drive_folder_id, mime_type=fields.get("mime_type"))
        fields["mime_type"] = fields.get("mime_type") or up.get("mimeType")
        rows = [self.store.insert("media", {**fields, "kind": k, "drive_file_id": up["id"], "status": "ready"})[0]
                for k in kinds]
        activity.log(self.store, "builtin_agent", "media_found", "media", rows[0]["id"], kinds=kinds)
        self.notifier.send(f"DotPost found a new {'image' if kinds == ['image'] else 'video'}: {path.name} "
                           f"({', '.join(kinds)}).")
        return rows

    # ---- cuts ----------------------------------------------------------------------
    def make_cuts(self) -> list[str]:
        done = []
        for row in self.store.select("media", {"status": "eq.cut_requested"}, order="created_at.asc"):
            claimed = self.store.patch("media", {"id": f"eq.{row['id']}", "status": "eq.cut_requested"},
                                       {"status": "cutting"})
            if not claimed:
                continue  # another helper took it
            try:
                self._cut(row)
                done.append(row["id"])
            except Exception as exc:  # noqa: BLE001 - report and carry on with the next cut
                self.store.patch("media", {"id": f"eq.{row['id']}"},
                                 {"status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:400]}"})
                self.notifier.send(f"DotPost couldn't make a {row['kind']} clip: {str(exc)[:200]}")
        self._save_drive()
        return done

    def _cut(self, row: dict[str, Any]) -> None:
        parents = self.store.select("media", {"id": f"eq.{row['parent_id']}"})
        if not parents:
            raise ValueError("the long video is gone")
        parent = parents[0]
        temp_src = None
        src = parent.get("source_path")
        if not src or not os.path.isfile(src):
            if not parent.get("drive_file_id"):
                raise ValueError("the long video is neither on this laptop nor in Drive")
            src = temp_src = self.drive().download(parent["drive_file_id"], suffix=".mp4")
        out_dir = tempfile.mkdtemp(prefix="dotpost-cut-")
        dst = os.path.join(out_dir, f"{(parent.get('title') or 'clip')[:40].replace(' ', '-')}-{row['kind']}.mp4")
        try:
            duration = float(parent.get("duration_s") or 0) or self.prober(src)["duration_s"]
            spec = row.get("spec") or {}
            self.runner(cut_command(src, dst, row["kind"], spec.get("start_s"), spec.get("end_s"), duration))
            info = self.prober(dst)
            up = self.drive().upload(dst, folder_id=self.drive_folder_id, mime_type="video/mp4")
            self.store.patch("media", {"id": f"eq.{row['id']}"}, {
                "status": "ready", "drive_file_id": up["id"], "mime_type": "video/mp4",
                "duration_s": round(info["duration_s"], 2), "size_bytes": os.path.getsize(dst), "error": None})
            activity.log(self.store, "builtin_agent", "clip_made", "media", row["id"], kind=row["kind"])
        finally:
            for f in (dst, temp_src):
                if f and os.path.exists(f):
                    os.unlink(f)
            os.rmdir(out_dir)

    def once(self) -> dict[str, int]:
        return {"added": len(self.scan()), "cut": len(self.make_cuts())}

    def watch(self, every_s: int = 30) -> None:  # pragma: no cover - laptop loop
        print(f"Watching {self.folder} every {every_s} seconds. Ctrl+C to stop.")
        while True:
            try:
                result = self.once()
                if any(result.values()):
                    print(result)
            except SystemExit:
                raise
            except Exception as exc:  # noqa: BLE001 - keep watching after a network blip
                print(f"helper: {type(exc).__name__}: {exc}", file=sys.stderr)
            time.sleep(every_s)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - laptop entry point
    import argparse

    from .api import store_from_settings
    from .config import Settings, load_dotenv
    from .notify import notifier_from_settings

    parser = argparse.ArgumentParser(prog="python -m dotpost.helper")
    parser.add_argument("mode", choices=["watch", "once"])
    args = parser.parse_args(argv)
    load_dotenv()
    settings = Settings.from_env()
    if not settings.media_folder:
        raise SystemExit("Set DOTPOST_MEDIA_FOLDER in .env to the folder you export videos to.")
    if not (settings.supabase_url and settings.supabase_service_key and settings.token_key):
        raise SystemExit("Set SUPABASE_URL, SUPABASE_SERVICE_KEY and TOKEN_KEY in .env first.")
    helper = Helper(store_from_settings(settings), TokenCipher(settings.token_key),
                    notifier_from_settings(settings), settings.media_folder,
                    drive_folder_id=settings.drive_folder_id)
    if args.mode == "once":
        print(helper.once())
    else:
        helper.watch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
