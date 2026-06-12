"""FillerInjector — a natural, in-character "thinking" beat that masks LLM latency.

The offline demo proved the masking idea; this is the live, human-feeling version.
When the player finishes a turn, we buy a moment with a short in-character reaction
*before* the real reply is ready — but a good one:

  - **Contextual:** a tiny, fast model (Haiku) reads what the player just said and
    reacts to it ("Hmm, the old mine..."), instead of a canned "let me think".
  - **Occasional:** humans don't go "hmm" before every sentence. We skip short
    turns and only fire some of the time, so it doesn't grate.
  - **Speakable:** plain text only — no stage directions like ``*wipes a mug*``,
    which a TTS would read aloud literally.

If the contextual call is slow or fails, we fall back to a clean canned line from
the persona's bank, so the beat is always there.

Placement: put this IMMEDIATELY BEFORE the TTS (after the LLM). End-of-turn is a
system frame that reaches us the instant the player stops, while the LLM's text
only arrives after its time-to-first-token — so the filler always lands first.
"""

from __future__ import annotations

import asyncio
import random

from anthropic import AsyncAnthropic
from loguru import logger

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    Frame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from . import personas


def _text_of(content) -> str:
    """Flatten an LLM message's content (str or list of blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return " ".join(parts)
    return ""


class FillerInjector(FrameProcessor):
    """Emits an occasional, contextual in-character filler while the real reply cooks."""

    def __init__(
        self,
        persona: personas.Persona,
        *,
        context: LLMContext,
        api_key: str,
        model: str = "claude-haiku-4-5",
        fire_probability: float = 0.6,
        min_words: int = 3,
        timeout_secs: float = 0.8,
    ) -> None:
        super().__init__()
        self._persona = persona
        self._context = context
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model
        self._fire_probability = fire_probability
        self._min_words = min_words
        self._timeout = timeout_secs
        self._armed = True
        self._system = (
            f"You are {persona.name}, {persona.style}. The user message is the line a "
            "player just said to you at the table. Reply with a VERY short (2-6 word) "
            "in-character reaction that buys a beat before you actually answer — echo a "
            "key word, grunt, or think aloud (e.g. \"Hm, the old mine...\"). Do NOT answer "
            "the question or reveal any information. Plain speakable text only: no quotes, "
            "no markup, no stage directions."
        )

    def _last_user_text(self) -> str:
        for msg in reversed(self._context.get_messages()):
            if isinstance(msg, dict) and msg.get("role") == "user":
                return _text_of(msg.get("content", "")).strip()
        return ""

    def _should_fire(self, player_text: str) -> bool:
        if len(player_text.split()) < self._min_words:
            return False  # quick exchanges feel more natural with no "hmm"
        return random.random() < self._fire_probability

    async def _contextual_filler(self, player_text: str) -> str | None:
        try:
            msg = await asyncio.wait_for(
                self._client.messages.create(
                    model=self._model,
                    max_tokens=24,
                    system=self._system,
                    messages=[{"role": "user", "content": player_text}],
                ),
                timeout=self._timeout,
            )
            text = "".join(b.text for b in msg.content if b.type == "text").strip()
            return text or None
        except Exception as e:  # timeout, API error, etc. — fall back to a canned line
            logger.debug(f"FillerInjector: contextual filler failed ({e}); using canned")
            return None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, UserStartedSpeakingFrame):
            self._armed = True
        elif isinstance(frame, BotStartedSpeakingFrame):
            self._armed = False
        elif isinstance(frame, UserStoppedSpeakingFrame) and self._armed:
            self._armed = False
            player_text = self._last_user_text()
            if self._should_fire(player_text):
                line = await self._contextual_filler(player_text) or self._persona.pick_filler()
                logger.debug(f"FillerInjector: emitting filler {line!r}")
                await self.push_frame(TTSSpeakFrame(line), FrameDirection.DOWNSTREAM)

        await self.push_frame(frame, direction)
