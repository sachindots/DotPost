"""Sign in to YouTube once and save a refresh token to .secrets/youtube.json.

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (a Desktop app OAuth client) in .env.
Run on your own computer:  python -m scripts.youtube_auth
"""

import secrets
import socket
import time
import urllib.parse
import webbrowser

import httpx

from scripts._common import pkce_pair, save_secret, settings, wait_for_redirect
from dotpost.adapters.youtube import SCOPES, TOKEN_URL


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    s = settings()
    if not s.google_client_id or not s.google_client_secret:
        raise SystemExit("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first (docs/SETUP.md, part 1).")
    port = free_port()
    redirect = f"http://127.0.0.1:{port}/callback"
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": s.google_client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    print("Opening Google sign-in. If no browser opens, visit:\n", url)
    webbrowser.open(url)
    got = wait_for_redirect(port)
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"Sign-in did not finish: {got.get('error', 'state mismatch')}")
    resp = httpx.post(TOKEN_URL, data={
        "client_id": s.google_client_id,
        "client_secret": s.google_client_secret,
        "code": got["code"],
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
    })
    resp.raise_for_status()
    tok = resp.json()
    if "refresh_token" not in tok:
        raise SystemExit("Google returned no refresh token. Remove DotPost's access at "
                         "myaccount.google.com/permissions and run this again.")
    path = save_secret("youtube", {
        "client_id": s.google_client_id,
        "client_secret": s.google_client_secret,
        "refresh_token": tok["refresh_token"],
        "access_token": tok["access_token"],
        "expires_at": time.time() + int(tok.get("expires_in", 3600)),
    })
    me = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                   headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
    title = (me.get("items") or [{}])[0].get("snippet", {}).get("title", "unknown")
    print(f"Saved {path}. Signed in to YouTube channel: {title}")


if __name__ == "__main__":
    main()
