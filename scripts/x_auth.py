"""Sign in to X once and save a refresh token to .secrets/x.json.

Only needed once you buy X API credit. In the X developer portal set the app's
callback URL to exactly http://127.0.0.1:8765/callback.
Run:  python -m scripts.x_auth
"""

import secrets
import time
import urllib.parse
import webbrowser

import httpx

from scripts._common import pkce_pair, save_secret, settings, wait_for_redirect

PORT = 8765
REDIRECT = f"http://127.0.0.1:{PORT}/callback"
SCOPES = "tweet.read tweet.write users.read media.write offline.access"


def main():
    s = settings()
    if not s.x_client_id:
        raise SystemExit("Set X_CLIENT_ID (and X_CLIENT_SECRET for a confidential app) in .env first.")
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    url = "https://x.com/i/oauth2/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": s.x_client_id, "redirect_uri": REDIRECT,
        "scope": SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    print("Opening X sign-in. If no browser opens, visit:\n", url)
    webbrowser.open(url)
    got = wait_for_redirect(PORT)
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"Sign-in did not finish: {got.get('error', 'state mismatch')}")
    auth = (s.x_client_id, s.x_client_secret) if s.x_client_secret else None
    resp = httpx.post("https://api.x.com/2/oauth2/token", auth=auth, data={
        "grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT,
        "code_verifier": verifier, "client_id": s.x_client_id})
    resp.raise_for_status()
    tok = resp.json()
    path = save_secret("x", {
        "client_id": s.x_client_id, "client_secret": s.x_client_secret or None,
        "refresh_token": tok["refresh_token"], "access_token": tok["access_token"],
        "expires_at": time.time() + int(tok.get("expires_in", 7200))})
    print(f"Saved {path}. Reading your profile costs about $0.01, so this script skips it.")


if __name__ == "__main__":
    main()
