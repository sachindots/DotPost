"""The interface every platform adapter follows.

Adding a platform means one new file that subclasses Adapter and one line in
adapters/registry.py. The scheduler and API never talk to a platform directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, ClassVar

import httpx


class Platform(str, Enum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    X = "x"


@dataclass
class MediaRef:
    kind: str  # "video" or "image"
    path: str | None = None  # local file (laptop helper, scripts)
    url: str | None = None  # public URL the platform can fetch
    mime_type: str | None = None


@dataclass
class PostRequest:
    text: str
    media: list[MediaRef] = field(default_factory=list)
    publish_at: datetime | None = None  # timezone-aware; None means now
    first_comment: str | None = None
    thread: list[str] = field(default_factory=list)  # extra X posts after the first
    options: dict[str, Any] = field(default_factory=dict)  # platform specific


@dataclass
class PostResult:
    platform_post_id: str
    url: str | None
    status: str  # "posted" or "scheduled" (platform publishes it later)
    cost_usd: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class PostStats:
    platform_post_id: str
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class AdapterError(Exception):
    """A platform call failed. retryable=True means trying again may work."""

    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


class PlatformDisabled(AdapterError):
    def __init__(self, platform: str):
        super().__init__(f"{platform} is switched off in DotPost settings", retryable=False)


def raise_for_platform(resp: httpx.Response, platform: str) -> None:
    """Turn an HTTP error into an AdapterError, marking 429 and 5xx as retryable."""
    if resp.is_success:
        return
    retryable = resp.status_code == 429 or resp.status_code >= 500
    body = resp.text[:500]
    raise AdapterError(
        f"{platform} API error {resp.status_code}: {body}",
        retryable=retryable,
        status_code=resp.status_code,
    )


class Adapter(ABC):
    platform: ClassVar[Platform]
    #: True when the platform itself publishes at the set time (YouTube publishAt),
    #: so DotPost uploads as soon as the post is scheduled instead of at post time.
    native_scheduling: ClassVar[bool] = False

    def __init__(self, credentials: dict[str, Any], client: httpx.Client | None = None):
        self.credentials = dict(credentials)
        self.client = client or httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0))
        self.credentials_changed = False

    @abstractmethod
    def validate(self, req: PostRequest) -> list[str]:
        """Return problems that would make the post fail. Empty list means fine."""

    @abstractmethod
    def publish(self, req: PostRequest) -> PostResult:
        ...

    @abstractmethod
    def get_stats(self, platform_post_id: str) -> PostStats:
        ...

    def estimate_cost_usd(self, req: PostRequest) -> float:
        return 0.0
