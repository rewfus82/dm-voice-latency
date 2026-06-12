"""FillerInjector — a natural, in-character "thinking" beat that masks LLM latency.

The offline demo proved the masking idea; this is the live, human-feeling version.
When the player finishes a turn, we buy a moment with a short in-character reaction
*before* the real reply is ready — but a good one:

  - **Contextual:** a tiny, fast model (Haiku) reads what the player just said and
    reacts to it ("Hmm, the old mine..."), instead of a canned "let me think".
  - **Occasional:** humans don't go "hmm" before every sentence. We skip very
    short turns and only fire some of the time, so it doesn't grate.
  - **Speakable:** plain text only — no stage directions like ``*wipes a mug*``,
    which a TTS would read aloud literally.

If the contextual call is slow or fails, we fall back to a clean canned line from
the persona's bank, so the beat is always there.

Two processors cooperate:

  - ``TranscriptTap`` sits right after the STT and records the player's words into
    a shared ``TranscriptHolder`` as they stream in. This is the reliable place to
    read the transcript — by the time end-of-turn reaches the filler downstream,
    the words are already captured.
  - ``FillerInjector`` sits IMMEDIATELY BEFORE the TTS (after the LLM). End-of-turn
    is a system frame that reaches it the instant the player stops — ahead of the
    LLM's text, which only arrives after time-to-first-token — so the filler always
    lands first. It reads the holder to react in character.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

from anthropic import AsyncAnthropic
from loguru import logger

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from . import personas


@dataclass
class TranscriptHolder:
    """Shared slot for the player's current-turn transcript."""

    text: str = ""


class TranscriptTap(FrameProcessor):
    """Records the player's words into the holder. Place right after the STT.

    Resets on turn start and accumulates final transcripts, so by end-of-turn the
    holder has this turn's words (and never a stale previous turn's).
    """

    def __init__(self, holder: TranscriptHolder) -> None:
        super().__init__()
        self._holder = holder

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, UserStartedSpeakingFrame):
            self._holder.text = ""
        elif isinstance(frame, TranscriptionFrame) and not isinstance(
            frame, InterimTranscriptionFrame
        ):
            self._holder.text = f"{self._holder.text} {frame.text}".strip()
        await self.push_frame(frame, direction)


class FillerInjector(FrameProcessor):
    """Emits an occasional, contextual in-character filler while the real reply cooks."""

    def __init__(
        self,
        persona: personas.Persona,
        *,
        holder: TranscriptHolder,
        api_key: str,
        model: str = "claude-haiku-4-5",
        contextual: bool = False,
        fire_probability: float = 0.6,
        min_words: int = 3,
        timeout_secs: float = 0.8,
    ) -> None:
        super().__init__()
        self._persona = persona
        self._holder = holder
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model
        # Contextual fillers react to the player's words, but need a (fast) model
        # call — which adds a small gap *before* the filler. Off by default so the
        # filler stays instant; flip on if you want reactions and accept the beat.
        self._contextual = contextual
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

    def _should_fire(self, player_text: str) -> bool:
        words = len(player_text.split())
        # Skip only when we KNOW the turn was tiny (a known short utterance). If we
        # have no transcript yet (words == 0), don't suppress — fall through to the
        # probability roll so the beat doesn't silently disappear.
        if 0 < words < self._min_words:
            return False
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
            player_text = self._holder.text
            if self._should_fire(player_text):
                line = None
                if self._contextual and player_text:
                    line = await self._contextual_filler(player_text)
                line = line or self._persona.pick_filler()  # instant, no gap
                logger.debug(f"FillerInjector: emitting filler {line!r}")
                await self.push_frame(TTSSpeakFrame(line), FrameDirection.DOWNSTREAM)

        await self.push_frame(frame, direction)
