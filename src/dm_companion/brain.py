"""Grok text brain — xAI via the OpenAI-compatible API, with cost tracking.

xAI does prompt caching automatically on the stable prefix, so we keep the playbook
(system prompt) first and unchanging and put the volatile transcript in the user turn.
No explicit cache_control parameter is needed.
"""

from __future__ import annotations

from dataclasses import dataclass

from openai import AsyncOpenAI

XAI_BASE_URL = "https://api.x.ai/v1"


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0

    def summary(self) -> str:
        cached = f", {self.cached_tokens} cached" if self.cached_tokens else ""
        return (
            f"{self.calls} calls, {self.prompt_tokens} prompt{cached}, "
            f"{self.completion_tokens} completion tokens"
        )


class Grok:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=XAI_BASE_URL)
        self._model = model
        self.usage = Usage()

    async def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float = 0.3
    ) -> str:
        resp = await self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        self._track(resp)
        return (resp.choices[0].message.content or "").strip()

    async def suggest(self, system_prompt: str, transcript: str) -> str:
        """Return one short suggestion, or "" to stay silent."""
        return await self.complete(system_prompt, transcript, max_tokens=120, temperature=0.3)

    async def chat(self, messages: list, *, tools: list | None = None, max_tokens: int = 1024,
                   temperature: float = 0.4):
        """Tool-calling chat turn. Returns the raw assistant message (has .content and
        .tool_calls). The caller manages history and executes any tool calls."""
        kwargs: dict = dict(
            model=self._model, messages=messages, max_tokens=max_tokens, temperature=temperature
        )
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        resp = await self._client.chat.completions.create(**kwargs)
        self._track(resp)
        return resp.choices[0].message

    def _track(self, resp) -> None:
        self.usage.calls += 1
        u = getattr(resp, "usage", None)
        if not u:
            return
        self.usage.prompt_tokens += getattr(u, "prompt_tokens", 0) or 0
        self.usage.completion_tokens += getattr(u, "completion_tokens", 0) or 0
        details = getattr(u, "prompt_tokens_details", None)
        if details is not None:
            self.usage.cached_tokens += getattr(details, "cached_tokens", 0) or 0
