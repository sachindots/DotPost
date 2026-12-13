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
