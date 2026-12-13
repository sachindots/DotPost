"""Activity log: one row for everything an agent or the owner changes."""

from __future__ import annotations

from typing import Any

from .store import Store


def log(store: Store, actor: str, action: str, item_type: str | None = None,
        item_id: Any = None, **detail: Any) -> None:
    try:
        store.insert("activity_log", {
            "actor": actor, "action": action, "item_type": item_type,
            "item_id": str(item_id) if item_id is not None else None,
            "detail": {k: v for k, v in detail.items() if v is not None},
        })
    except Exception:  # noqa: BLE001 - the log must never stop the work
        pass
