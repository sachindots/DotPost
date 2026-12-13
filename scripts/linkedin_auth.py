"""Sign in to LinkedIn once and save the token to .secrets/linkedin.json.

Needs a LinkedIn app (developer.linkedin.com) with the products "Sign In with
LinkedIn using OpenID Connect" and "Share on LinkedIn", and the redirect URL
http://127.0.0.1:8765/callback. Put LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env.
LinkedIn tokens last about 60 days; DotPost warns you in Telegram a week before.

Run on your own computer:  python -m scripts.linkedin_auth
Then:  python -m scripts.register_account linkedin
"""

import os
import secrets
import time
import urllib.parse
import webbrowser

import httpx

from scripts._common import save_secret, settings, wait_for_redirect

PORT = 8765
SCOPES = ["openid", "profile", "w_member_social"]


def main():
    settings()  # loads .env
    client_id = os.environ.get("LINKEDIN_CLIENT_ID", "")
    client_secret = os.environ.get("LINKEDIN_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise SystemExit("Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env first (docs/SETUP.md).")
    redirect = f"http://127.0.0.1:{PORT}/callback"
    state = secrets.token_urlsafe(16)
    url = "https://www.linkedin.com/oauth/v2/authorization?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect,
        "state": state, "scope": " ".join(SCOPES)})
    print("Opening LinkedIn sign-in. If no browser opens, visit:\n", url)
    webbrowser.open(url)
    got = wait_for_redirect(PORT)
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"Sign-in did not finish: {got.get('error_description') or got.get('error') or 'state mismatch'}")
    resp = httpx.post("https://www.linkedin.com/oauth/v2/accessToken", data={
        "grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect,
        "client_id": client_id, "client_secret": client_secret})
    resp.raise_for_status()
    tok = resp.json()
    me = httpx.get("https://api.linkedin.com/v2/userinfo",
                   headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
    path = save_secret("linkedin", {
        "access_token": tok["access_token"],
        "expires_at": time.time() + int(tok.get("expires_in", 5184000)),
        "author_urn": f"urn:li:person:{me['sub']}",
        "name": me.get("name"),
    })
    print(f"Saved {path} for {me.get('name') or 'your LinkedIn profile'}.")


if __name__ == "__main__":
    main()
