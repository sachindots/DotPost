import httpx

from dotpost.media_url import drive_direct_url, drive_file_id, probe_media_url


def test_drive_ids():
    url = "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing"
    assert drive_file_id(url) == "1AbCdEfGhIjKlMnOp"
    assert "id=1AbCdEfGhIjKlMnOp" in drive_direct_url(url)
    assert drive_direct_url("https://cdn.example/a.mp4") == "https://cdn.example/a.mp4"


def client(resp):
    return httpx.Client(transport=httpx.MockTransport(lambda r: resp))


def test_probe_html_page_fails():
    r = probe_media_url("https://x", client(httpx.Response(200, headers={"content-type": "text/html"},
                                                          content=b"<!DOCTYPE html><html>")))
    assert not r.is_media and "web page" in r.note


def test_probe_video_passes():
    r = probe_media_url("https://x", client(httpx.Response(
        206, headers={"content-type": "video/mp4", "content-range": "bytes 0-3/5000"}, content=b"\0\0\0\x18")))
    assert r.is_media and r.content_length == 5000
