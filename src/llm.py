"""Provider-agnostic async LLM wrapper with retry and secondary-model fallback."""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
from dataclasses import dataclass, field
from typing import Any, Optional, Type, TypeVar

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMConfig:
    provider: str = os.getenv("LLM_PROVIDER", "gemini")
    primary_model: str = os.getenv("LLM_PRIMARY_MODEL", "gemini-2.5-flash")
    fallback_model: str = os.getenv("LLM_FALLBACK_MODEL", "gemini-2.5-flash-lite")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    timeout_seconds: float = 45.0
    max_retries: int = 3


@dataclass
class LLMUsageStats:
    calls: int = 0
    retries: int = 0
    fallbacks: int = 0
    failures: int = 0
    prompt_chars: int = 0
    completion_chars: int = 0
    models_used: list[str] = field(default_factory=list)


class LLMUnavailableError(RuntimeError):
    """Raised when no LLM provider key is configured or all models fail."""


def _extract_json_block(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


class AsyncLLMClient:
    """Async LLM client supporting Gemini and OpenAI-compatible APIs via config."""

    def __init__(self, config: Optional[LLMConfig] = None) -> None:
        self.config = config or LLMConfig()
        self.stats = LLMUsageStats()

    def is_configured(self) -> bool:
        if self.config.provider == "gemini":
            return bool(self.config.gemini_api_key.strip())
        if self.config.provider == "openai_compatible":
            return bool(self.config.openai_api_key.strip())
        return False

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: Type[T],
        temperature: float = 0.1,
    ) -> tuple[T, str]:
        """Call primary model with retries, falling back to fallback_model on failure."""
        if not self.is_configured():
            raise LLMUnavailableError(
                f"LLM provider '{self.config.provider}' has no API key configured in .env."
            )

        models = [self.config.primary_model]
        if self.config.fallback_model and self.config.fallback_model != self.config.primary_model:
            models.append(self.config.fallback_model)

        last_err: Optional[Exception] = None
        for idx, model_name in enumerate(models):
            if idx > 0:
                self.stats.fallbacks += 1
            for attempt in range(self.config.max_retries):
                try:
                    raw = await self._call_provider(
                        model_name=model_name,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        temperature=temperature,
                    )
                    parsed = _extract_json_block(raw)
                    validated = schema_model.model_validate(parsed)
                    self.stats.calls += 1
                    self.stats.prompt_chars += len(system_prompt) + len(user_prompt)
                    self.stats.completion_chars += len(raw)
                    self.stats.models_used.append(model_name)
                    return validated, model_name
                except Exception as exc:
                    last_err = exc
                    self.stats.retries += 1
                    backoff = (0.75 * (2**attempt)) + random.uniform(0.0, 0.35)
                    await asyncio.sleep(backoff)

        self.stats.failures += 1
        raise LLMUnavailableError(f"All LLM models failed ({models}): {last_err}")

    async def _call_provider(
        self,
        *,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> str:
        if self.config.provider == "gemini":
            return await self._call_gemini(model_name, system_prompt, user_prompt, temperature)
        if self.config.provider == "openai_compatible":
            return await self._call_openai_compat(model_name, system_prompt, user_prompt, temperature)
        raise ValueError(f"Unsupported LLM_PROVIDER: {self.config.provider}")

    async def _call_gemini(
        self, model_name: str, system_prompt: str, user_prompt: str, temperature: float
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={self.config.gemini_api_key}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini returned no candidates: {data}")
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts)

    async def _call_openai_compat(
        self, model_name: str, system_prompt: str, user_prompt: str, temperature: float
    ) -> str:
        url = f"{self.config.openai_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {self.config.openai_api_key}"}
        payload = {
            "model": model_name,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
