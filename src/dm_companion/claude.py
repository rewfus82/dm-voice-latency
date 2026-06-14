"""Claude brain (Anthropic) — the reasoning model for plan mode and recaps.

Grok handles the fast at-the-table loop; Claude does the thinking work (campaign design,
candid critique, summaries), where quality matters more than latency. Temperature is left
at the model default so this works across Claude models (Opus 4.x rejects temperature).
"""

from __future__ import annotations

from anthropic import AsyncAnthropic

from .brain import Usage


class Claude:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model
        self.usage = Usage()

    @staticmethod
    def _system_blocks(system: str) -> list:
        # Cache the (stable, possibly large) system prompt across turns.
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def _track(self, msg) -> None:
        self.usage.calls += 1
        u = getattr(msg, "usage", None)
        if not u:
            return
        self.usage.prompt_tokens += getattr(u, "input_tokens", 0) or 0
        self.usage.completion_tokens += getattr(u, "output_tokens", 0) or 0
        self.usage.cached_tokens += getattr(u, "cache_read_input_tokens", 0) or 0

    async def complete(self, system: str, user: str, *, max_tokens: int = 900) -> str:
        """Single-shot completion (used for recaps)."""
        msg = await self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=self._system_blocks(system),
            messages=[{"role": "user", "content": user}],
        )
        self._track(msg)
        return "".join(b.text for b in msg.content if b.type == "text").strip()

    async def create(self, system: str, messages: list, *, tools: list | None = None,
                     max_tokens: int = 1024):
        """Tool-calling turn. Returns the raw Anthropic message (content is a list of blocks:
        'text' and 'tool_use'); the caller manages history and tool_result blocks."""
        kwargs: dict = dict(
            model=self._model,
            max_tokens=max_tokens,
            system=self._system_blocks(system),
            messages=messages,
        )
        if tools:
            kwargs["tools"] = tools
        msg = await self._client.messages.create(**kwargs)
        self._track(msg)
        return msg
