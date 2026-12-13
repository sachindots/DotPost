"""Pick the adapter for a platform and decide whether it may post right now."""

from __future__ import annotations

from typing import Any, Mapping

import httpx

from .base import Adapter, Platform, PlatformDisabled
from .instagram import InstagramAdapter
from .linkedin import LinkedInAdapter
from .x import XAdapter
from .youtube import YouTubeAdapter

ADAPTERS: dict[Platform, type[Adapter]] = {
    Platform.YOUTUBE: YouTubeAdapter,
    Platform.INSTAGRAM: InstagramAdapter,
    Platform.X: XAdapter,
    Platform.LINKEDIN: LinkedInAdapter,
}


def build_adapter(
    platform: str | Platform,
    credentials: dict[str, Any],
    *,
    client: httpx.Client | None = None,
    graph_version: str = "v23.0",
) -> Adapter:
    p = Platform(platform)
    cls = ADAPTERS[p]
    if cls is InstagramAdapter:
        return InstagramAdapter(credentials, client, graph_version=graph_version)
    return cls(credentials, client)


def platform_enabled(switches: Mapping[str, bool], platform: str | Platform) -> bool:
    """Global per-platform switch. Unknown platforms are off."""
    return bool(switches.get(Platform(platform).value, False))


def ensure_enabled(switches: Mapping[str, bool], account: Mapping[str, Any]) -> None:
    platform = account["platform"]
    if not platform_enabled(switches, platform) or not account.get("enabled", True):
        raise PlatformDisabled(platform)
