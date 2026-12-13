"""Helpers shared by the setup scripts. Secrets are written to .secrets/ (gitignored)."""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".secrets"
sys.path.insert(0, str(ROOT))

from dotpost.config import Settings, load_dotenv  # noqa: E402


def settings() -> Settings:
    load_dotenv(str(ROOT / ".env"))
    return Settings.from_env()


def save_secret(name: str, data: dict) -> Path:
    SECRETS.mkdir(mode=0o700, exist_ok=True)
    path = SECRETS / f"{name}.json"
    path.write_text(json.dumps(data, indent=2))
    os.chmod(path, 0o600)
    return path


def load_secret(name: str) -> dict:
    path = SECRETS / f"{name}.json"
    if not path.exists():
        sys.exit(f"{path} not found. Run scripts/{name}_auth.py first.")
    return json.loads(path.read_text())


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def wait_for_redirect(port: int, path: str = "/callback") -> dict[str, str]:
    """Run a one-shot web server on 127.0.0.1 and return the redirect's query."""
    result: dict[str, str] = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != path:
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h3>DotPost: signed in. You can close this tab.</h3>")
            done.set()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    done.wait()
    server.shutdown()
    return result


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def google_sign_in(scopes: list[str]) -> dict:
    """Google sign-in in the browser (PKCE, loopback). Returns the token response plus client details."""
    import time
    import webbrowser

    import httpx

    s = settings()
    if not s.google_client_id or not s.google_client_secret:
        raise SystemExit("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first (docs/SETUP.md, part 1).")
    port = free_port()
    redirect = f"http://127.0.0.1:{port}/callback"
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": s.google_client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    print("Opening Google sign-in. If no browser opens, visit:\n", url)
    webbrowser.open(url)
    got = wait_for_redirect(port)
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"Sign-in did not finish: {got.get('error', 'state mismatch')}")
    resp = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": s.google_client_id, "client_secret": s.google_client_secret, "code": got["code"],
        "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect,
    })
    resp.raise_for_status()
    tok = resp.json()
    if "refresh_token" not in tok:
        raise SystemExit("Google returned no refresh token. Remove DotPost's access at "
                         "myaccount.google.com/permissions and run this again.")
    return {"client_id": s.google_client_id, "client_secret": s.google_client_secret,
            "refresh_token": tok["refresh_token"], "access_token": tok["access_token"],
            "expires_at": time.time() + int(tok.get("expires_in", 3600))}


def dotpost_store():
    """The Supabase store and token cipher, for scripts that save to DotPost directly."""
    from dotpost.crypto import TokenCipher
    from dotpost.store import SupabaseStore

    s = settings()
    if not (s.supabase_url and s.supabase_service_key and s.token_key):
        raise SystemExit("Set SUPABASE_URL, SUPABASE_SERVICE_KEY and TOKEN_KEY in .env first.")
    return SupabaseStore(s.supabase_url, s.supabase_service_key), TokenCipher(s.token_key)
