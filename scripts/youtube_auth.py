"""Sign in to YouTube once and save a refresh token to .secrets/youtube.json.

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (a Desktop app OAuth client) in .env.
Run on your own computer:  python -m scripts.youtube_auth
Then add the channel to DotPost:  python -m scripts.register_account youtube
"""

import httpx

from scripts._common import google_sign_in, save_secret
from dotpost.adapters.youtube import SCOPES


def main():
    creds = google_sign_in(SCOPES)
    me = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                   headers={"Authorization": f"Bearer {creds['access_token']}"}).json()
    item = (me.get("items") or [{}])[0]
    creds["channel_id"] = item.get("id")
    creds["channel_title"] = item.get("snippet", {}).get("title")
    path = save_secret("youtube", creds)
    print(f"Saved {path}. Signed in to YouTube channel: {creds['channel_title'] or 'unknown'}")


if __name__ == "__main__":
    main()
