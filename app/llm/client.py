"""One client for both cloud (OpenRouter) and local models (Ollama, vLLM ...).

All of them speak the "OpenAI-compatible" chat API, so switching is only a
matter of base URL + model name.
"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import config


class LLMError(Exception):
    pass


@dataclass
class LLMResponse:
    data: dict[str, Any]
    raw_text: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class ChatModel(Protocol):
    name: str

    def complete_json(self, system: str, user_text: str, images: list[bytes] | None = None) -> LLMResponse: ...


def parse_json_answer(text: str) -> dict[str, Any]:
    """Models sometimes wrap JSON in ``` fences or add a sentence. Be forgiving."""
    if not text:
        raise LLMError("empty answer")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE | re.MULTILINE)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("answer was not JSON")
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"answer was not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("answer JSON was not an object")
    return data


class OpenAICompatibleModel:
    def __init__(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 120,
        extra_body: dict | None = None,
        extra_headers: dict | None = None,
    ):
        if not model:
            raise LLMError(f"No model name configured for provider '{provider}'")
        from openai import OpenAI

        self.provider = provider
        self.model = model
        self.name = f"{provider}:{model}"
        self.extra_body = extra_body or {}
        self.extra_headers = extra_headers or {}
        self._client = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=timeout, max_retries=1)

    def complete_json(self, system: str, user_text: str, images: list[bytes] | None = None) -> LLMResponse:
        if images:
            content: Any = [{"type": "text", "text": user_text}] + [
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64," + base64.b64encode(img).decode()},
                }
                for img in images
            ]
        else:
            content = user_text
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "extra_body": self.extra_body or None,
            "extra_headers": self.extra_headers or None,
        }
        start = time.monotonic()
        try:
            try:
                resp = self._client.chat.completions.create(response_format={"type": "json_object"}, **kwargs)
            except Exception as exc:  # some models/servers do not support response_format
                if "response_format" not in str(exc) and "json" not in str(exc).lower():
                    raise
                resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc
        latency = int((time.monotonic() - start) * 1000)

        text = (resp.choices[0].message.content or "") if resp.choices else ""
        usage = getattr(resp, "usage", None)
        cost = None
        prompt_t = completion_t = None
        if usage is not None:
            prompt_t = getattr(usage, "prompt_tokens", None)
            completion_t = getattr(usage, "completion_tokens", None)
            extra = getattr(usage, "model_extra", None) or {}
            cost = extra.get("cost") if isinstance(extra, dict) else None
        return LLMResponse(
            data=parse_json_answer(text),
            raw_text=text,
            model=self.name,
            latency_ms=latency,
            prompt_tokens=prompt_t,
            completion_tokens=completion_t,
            cost_usd=float(cost) if cost is not None else None,
        )


def build_model(provider: str = "", model: str = "") -> ChatModel | None:
    """Create a model from settings. Returns None when AI is switched off."""
    provider = (provider or config.llm_provider or "off").lower()
    if provider in ("", "off", "none", "rules"):
        return None
    if provider == "openrouter":
        if not config.openrouter_api_key:
            raise LLMError("OPENROUTER_API_KEY is not set in .env")
        extra_body: dict[str, Any] = {"usage": {"include": True}}
        if config.openrouter_deny_data_collection:
            extra_body["provider"] = {"data_collection": "deny"}
        return OpenAICompatibleModel(
            "openrouter",
            config.openrouter_base_url,
            config.openrouter_api_key,
            model or config.openrouter_model,
            timeout=config.llm_timeout,
            extra_body=extra_body,
            extra_headers={"X-Title": config.app_name},
        )
    if provider == "local":
        return OpenAICompatibleModel(
            "local",
            config.local_llm_base_url,
            config.local_llm_api_key,
            model or config.local_llm_model,
            timeout=config.llm_timeout,
        )
    raise LLMError(f"Unknown LLM provider '{provider}'")


def available_providers() -> list[dict[str, Any]]:
    """For the settings page: which providers are configured in .env."""
    return [
        {"id": "off", "configured": True, "model": ""},
        {
            "id": "openrouter",
            "configured": bool(config.openrouter_api_key),
            "model": config.openrouter_model,
        },
        {"id": "local", "configured": bool(config.local_llm_base_url), "model": config.local_llm_model},
    ]
