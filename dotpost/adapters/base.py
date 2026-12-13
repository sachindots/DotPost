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
    LINKEDIN = "linkedin"


@dataclass
class MediaRef:
    kind: str  # "video" or "image"
    path: str | None = None  # local file (laptop helper, scripts)
    url: str | None = None  # public URL the platform can fetch
    mime_type: str | None = None
    drive_file_id: str | None = None  # Google Drive file; the publisher downloads it first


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


@dataclass
class AccountStats:
    followers: int | None = None
    reach: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class CommentItem:
    platform_comment_id: str
    author: str | None
    body: str | None
    commented_at: str | None = None  # ISO time from the platform
    is_own: bool = False  # written by the account itself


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

    # Optional abilities. Adapters that can't do one raise NotSupported, and the
    # jobs skip that platform.
    def reschedule(self, platform_post_id: str, publish_at: datetime) -> None:
        raise NotSupported(f"{self.platform.value} can't move a post that is already on the platform")

    def unschedule(self, platform_post_id: str) -> None:
        raise NotSupported(f"{self.platform.value} can't cancel a post that is already on the platform")

    def get_account_stats(self) -> AccountStats:
        raise NotSupported(f"{self.platform.value} account stats are not available")

    def list_comments(self, platform_post_id: str) -> list[CommentItem]:
        raise NotSupported(f"{self.platform.value} comments are not available")

    def reply_comment(self, platform_post_id: str, platform_comment_id: str, text: str) -> str:
        raise NotSupported(f"{self.platform.value} comment replies are not available")


class NotSupported(AdapterError):
    def __init__(self, message: str):
        super().__init__(message, retryable=False)
