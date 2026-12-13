"""Phase 0 test posts and checks, run on your own computer with .secrets/ filled in.

Nothing is posted without --yes. Without it each command only checks and prints.

  python -m scripts.test_post probe-url "https://drive.google.com/file/d/.../view"
  python -m scripts.test_post youtube --file clip.mp4 --title "DotPost test" --privacy public [--yes]
  python -m scripts.test_post instagram --video-url URL --caption "DotPost test" [--yes]
  python -m scripts.test_post instagram --file clip.mp4 --caption "DotPost test" [--yes]
  python -m scripts.test_post x --text "DotPost test" [--yes]      (only when PLATFORM_X=true)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from scripts._common import load_secret, save_secret, settings
from dotpost.adapters import MediaRef, PostRequest
from dotpost.adapters.instagram import InstagramAdapter
from dotpost.adapters.x import XAdapter
from dotpost.adapters.youtube import YouTubeAdapter
from dotpost.media_url import drive_direct_url, drive_file_id, probe_media_url


def cmd_probe(args):
    urls = [args.url]
    if drive_file_id(args.url):
        urls.append(drive_direct_url(args.url))
    for url in urls:
        r = probe_media_url(url)
        print(f"\n{url}\n  status {r.status_code}, type {r.content_type or '-'}, "
              f"size {r.content_length or '?'}\n  {r.note}")


def _finish(name, adapter):
    if adapter.credentials_changed:
        save_secret(name, adapter.credentials)


def cmd_youtube(args):
    yt = YouTubeAdapter(load_secret("youtube"))
    req = PostRequest(
        text=args.description or args.title,
        media=[MediaRef(kind="video", path=args.file)],
        publish_at=datetime.fromisoformat(args.publish_at) if args.publish_at else None,
        options={"title": args.title, "description": args.description or "", "privacy": args.privacy,
                 "tags": args.tags or []},
    )
    problems = yt.validate(req)
    if problems:
        sys.exit("Not ready: " + "; ".join(problems))
    print("Would upload with:", json.dumps(yt._metadata(req), indent=2))
    if not args.yes:
        print("\nDry run only. Add --yes to upload.")
        return
    res = yt.publish(req)
    video = yt.get_video(res.platform_post_id)
    actual = video["status"]["privacyStatus"]
    wanted = yt._metadata(req)["status"]["privacyStatus"]
    _finish("youtube", yt)
    print(f"\nUploaded: {res.url}\nAsked for privacy '{wanted}', YouTube reports '{actual}'.")
    if wanted != actual:
        print("YouTube changed the privacy, so this unaudited app's uploads are being locked. "
              "An API audit is needed before public posting.")
    else:
        print("Privacy kept as asked, so no audit is needed for this.")


def cmd_instagram(args):
    s = settings()
    ig = InstagramAdapter(load_secret("instagram"), graph_version=s.meta_graph_version)
    if args.video_url or args.image_url:
        url = args.video_url or args.image_url
        if drive_file_id(url) and not args.no_drive_rewrite:
            url = drive_direct_url(url)
            print(f"Using the direct Drive link: {url}")
        probe = probe_media_url(url)
        print(f"Link check: {probe.note}")
        media = [MediaRef(kind="video" if args.video_url else "image", url=url)]
        options = {}
    elif args.file:
        media, options = [MediaRef(kind="video", path=args.file)], {"resumable": True}
    else:
        sys.exit("Give --video-url, --image-url or --file")
    req = PostRequest(text=args.caption, media=media, first_comment=args.first_comment, options=options)
    problems = ig.validate(req)
    if problems:
        sys.exit("Not ready: " + "; ".join(problems))
    quota = ig.publishing_quota()
    print(f"API posts used in the last 24 hours: {quota.get('quota_usage', '?')}")
    if not args.yes:
        print("\nDry run only. Add --yes to post publicly to Instagram.")
        return
    res = ig.publish(req)
    print(f"\nPosted: {res.url or res.platform_post_id}")
    if res.extra.get("first_comment_error"):
        print("First comment failed:", res.extra["first_comment_error"])


def cmd_x(args):
    s = settings()
    if not s.platform_defaults.get("x"):
        sys.exit("X is switched off (PLATFORM_X=false). Buy API credit first, then set PLATFORM_X=true.")
    x = XAdapter(load_secret("x"))
    req = PostRequest(text=args.text)
    problems = x.validate(req)
    if problems:
        sys.exit("Not ready: " + "; ".join(problems))
    main, reply = x.split_links(req)
    print(f"Main post: {main!r}\nReply: {reply!r}\nEstimated cost: ${x.estimate_cost_usd(req):.3f}")
    if not args.yes:
        print("\nDry run only. Add --yes to post publicly to X.")
        return
    res = x.publish(req)
    _finish("x", x)
    print(f"\nPosted: {res.url} (about ${res.cost_usd:.3f})")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("probe-url", help="check if a link serves the file itself")
    pr.add_argument("url")
    pr.set_defaults(fn=cmd_probe)

    yt = sub.add_parser("youtube")
    yt.add_argument("--file", required=True)
    yt.add_argument("--title", required=True)
    yt.add_argument("--description")
    yt.add_argument("--tags", nargs="*")
    yt.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    yt.add_argument("--publish-at", help="e.g. 2026-12-14T19:30:00+05:30 (uploads private, YouTube publishes)")
    yt.add_argument("--yes", action="store_true")
    yt.set_defaults(fn=cmd_youtube)

    ig = sub.add_parser("instagram")
    ig.add_argument("--video-url")
    ig.add_argument("--image-url")
    ig.add_argument("--file", help="local video, uploaded straight to Instagram")
    ig.add_argument("--caption", required=True)
    ig.add_argument("--first-comment")
    ig.add_argument("--no-drive-rewrite", action="store_true", help="send a Drive link exactly as given")
    ig.add_argument("--yes", action="store_true")
    ig.set_defaults(fn=cmd_instagram)

    x = sub.add_parser("x")
    x.add_argument("--text", required=True)
    x.add_argument("--yes", action="store_true")
    x.set_defaults(fn=cmd_x)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
