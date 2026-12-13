"""Encrypted credentials for services that are not posting accounts (Google Drive)."""

from __future__ import annotations

from typing import Any

from .crypto import TokenCipher
from .store import Store


def get_connection(store: Store, cipher: TokenCipher, name: str) -> dict[str, Any] | None:
    rows = store.select("connections", {"name": f"eq.{name}"})
    return cipher.decrypt(rows[0]["credentials_encrypted"]) if rows else None


def save_connection(store: Store, cipher: TokenCipher, name: str, credentials: dict[str, Any]) -> None:
    store.upsert("connections", [{"name": name, "credentials_encrypted": cipher.encrypt(credentials)}], "name")
