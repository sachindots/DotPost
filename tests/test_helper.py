"""The laptop helper: folder pickup and real ffmpeg cuts (skipped without ffmpeg)."""

import os
import shutil
import subprocess

import pytest

from dotpost.connections import save_connection
from dotpost.crypto import TokenCipher
from dotpost.helper import Helper, cut_command, probe
from dotpost.notify import NullNotifier
from dotpost.store import MemoryStore

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class FakeDrive:
    def __init__(self, creds):
        self.credentials = creds
        self.credentials_changed = False
        self.files = {}

    def upload(self, path, folder_id=None, mime_type=None):
        fid = f"D{len(self.files) + 1}"
        with open(path, "rb") as fh:
            self.files[fid] = fh.read()
        return {"id": fid, "mimeType": mime_type or "video/mp4", "size": str(len(self.files[fid]))}

    def download(self, file_id, suffix=""):
        raise AssertionError("should use the local file")


def make_helper(tmp_path, prober=None):
    store, key = MemoryStore(), TokenCipher.generate_key()
    cipher = TokenCipher(key)
    save_connection(store, cipher, "google_drive", {"refresh_token": "r"})
    drives = []

    def factory(creds):
        drives.append(FakeDrive(creds))
        return drives[-1]

    kw = {"prober": prober} if prober else {}
    return Helper(store, cipher, NullNotifier(), str(tmp_path), drive_factory=factory, **kw), store, drives


def test_cut_command_limits():
    cmd = cut_command("in.mp4", "out.mp4", "short", 10, None, 500)
    assert cmd[cmd.index("-ss") + 1] == "10.000" and cmd[cmd.index("-t") + 1] == "60.000"
    assert "crop=1080:1920" in cmd[cmd.index("-vf") + 1]
    cmd = cut_command("in.mp4", "out.mp4", "x_clip", 0, 30, 20)
    assert cmd[cmd.index("-t") + 1] == "20.000"
    with pytest.raises(ValueError):
        cut_command("in.mp4", "out.mp4", "reel", 50, 40, 100)


def test_scan_waits_until_file_stops_growing(tmp_path):
    shapes = {"talk.mp4": (600.0, 1920, 1080), "tip.mp4": (40.0, 1080, 1920)}
    helper, store, drives = make_helper(
        tmp_path, prober=lambda p: dict(zip(("duration_s", "width", "height"), shapes[os.path.basename(p)])))
    (tmp_path / "talk.mp4").write_bytes(b"x" * 10)
    (tmp_path / "tip.mp4").write_bytes(b"y" * 10)
    (tmp_path / "cover.png").write_bytes(b"z")
    (tmp_path / "notes.txt").write_text("skip")
    assert helper.scan() == []  # first look only records sizes
    rows = helper.scan()
    assert sorted(r["kind"] for r in rows) == ["image", "long", "reel", "short"]
    assert all(r["status"] == "ready" and r["drive_file_id"] for r in rows)
    assert helper.scan() == []  # not added twice
    assert len(helper.notifier.sent) == 3


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_real_cut_with_ffmpeg(tmp_path):
    src = tmp_path / "long.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=8",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True)
    info = probe(str(src))
    assert info["width"] == 640 and round(info["duration_s"]) == 8
    helper, store, drives = make_helper(tmp_path / "watch")
    long = store.insert("media", {"kind": "long", "status": "ready", "source_path": str(src),
                                  "duration_s": info["duration_s"], "title": "My talk"})[0]
    reel = store.insert("media", {"kind": "reel", "parent_id": long["id"], "status": "cut_requested",
                                  "spec": {"start_s": 2, "end_s": 5}})[0]
    assert helper.make_cuts() == [reel["id"]]
    done = store.select("media", {"id": f"eq.{reel['id']}"})[0]
    assert done["status"] == "ready" and done["drive_file_id"] == "D1"
    assert abs(done["duration_s"] - 3) < 0.3
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(drives[0].files["D1"])
    out = probe(str(clip))
    assert (out["width"], out["height"]) == (1080, 1920)


def test_failed_cut_is_reported(tmp_path):
    helper, store, _ = make_helper(tmp_path)
    row = store.insert("media", {"kind": "short", "parent_id": "missing", "status": "cut_requested"})[0]
    assert helper.make_cuts() == []
    assert store.select("media", {"id": f"eq.{row['id']}"})[0]["status"] == "failed"
    assert "couldn't make" in helper.notifier.sent[0]
