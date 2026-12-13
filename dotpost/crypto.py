"""Encrypt platform tokens before they reach the database.

The key (TOKEN_KEY) lives only in the server's environment, never in Supabase,
so a database leak alone does not expose any platform account.
"""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class TokenCipher:
    def __init__(self, key: str):
        if not key:
            raise ValueError("TOKEN_KEY is empty. Make one with: python -m scripts.gen_keys")
        self._fernet = Fernet(key.encode() if isinstance(key, str) else key)

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode()

    def encrypt(self, credentials: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(credentials).encode()).decode()

    def decrypt(self, blob: str) -> dict[str, Any]:
        try:
            return json.loads(self._fernet.decrypt(blob.encode()))
        except InvalidToken as exc:
            raise ValueError("Could not decrypt credentials: wrong TOKEN_KEY?") from exc
