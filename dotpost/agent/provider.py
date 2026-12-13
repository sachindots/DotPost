"""The model behind the built-in agent, behind one small interface so it can be swapped.

Default: Groq's OpenAI-compatible API with a free open model. Any other
OpenAI-compatible endpoint works (set MODEL_BASE_URL, MODEL_NAME, MODEL_API_KEY),
including a local Ollama server (http://localhost:11434/v1).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol

import httpx


class ModelError(Exception):
    pass


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str, *, max_tokens: int = 800) -> str: ...


class OpenAICompatible:
    def __init__(self, base_url: str, api_key: str, model: str, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.name = f"{model} via {self.base_url}"
        self.client = client or httpx.Client(timeout=60.0)

    def complete(self, system: str, user: str, *, max_tokens: int = 800) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": 0.7,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        for attempt in range(3):
            resp = self.client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
            if resp.status_code == 429 or resp.status_code >= 500:
                time.sleep(min(2 ** attempt * 2, 10))
                continue
            if not resp.is_success:
                raise ModelError(f"model API error {resp.status_code}: {resp.text[:300]}")
            choice = (resp.json().get("choices") or [{}])[0]
            return (choice.get("message") or {}).get("content") or ""
        raise ModelError("model API kept refusing (rate limit or outage)")


class EchoProvider:
    """No model configured: return plain, predictable text so nothing breaks."""

    name = "none"

    def complete(self, system: str, user: str, *, max_tokens: int = 800) -> str:
        return ""


def provider_from_settings(settings) -> Provider:
    if settings.model_api_key or "localhost" in settings.model_base_url or "127.0.0.1" in settings.model_base_url:
        return OpenAICompatible(settings.model_base_url, settings.model_api_key, settings.model_name)
    return EchoProvider()


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_json(text: str) -> Any:
    """Pull the first JSON object or list out of a model reply."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ModelError("the model did not return JSON")
