"""FillerInjector — carry the latency-masking trick into the live Pipecat pipeline.

The offline demo proved the idea; this is the live version. The moment the player
finishes their turn, we push an instant, in-character filler ("Hmm, let me
think...") toward the TTS — *before* the LLM has produced anything. The filler
reaches the speaker in ~150ms while Claude is still generating the real reply
behind it, so the NPC reacts immediately instead of sitting in dead air.

Placement matters: put this processor IMMEDIATELY BEFORE the TTS (i.e. after the
LLM). The TTS synthesizes frames in arrival order, so the filler must reach it
before the LLM's text. End-of-turn is a *system* frame that propagates straight
through to us the instant the player stops, while the LLM's text only arrives
after its time-to-first-token (~0.5s+) — so a filler emitted here always lands
first. (Placing this before the user aggregator instead lets the aggregator's
context frame trigger the LLM and the generated audio reach the TTS first, which
makes the NPC say the filler AFTER the answer.)
"""

from __future__ import annotations

from loguru import logger

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    Frame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from . import personas


class FillerInjector(FrameProcessor):
    """Emits one in-character filler per player turn while the real reply cooks.

    We fire on the player's end-of-turn (``UserStoppedSpeakingFrame``) and arm a
    guard so we don't double-fire within a turn. Fillers are short and
    non-committal (see ``personas.py``) so that if the player keeps talking — a
    false turn-end — barging over the filler still feels natural rather than like
    the NPC rudely cutting in.
    """

    def __init__(self, persona: personas.Persona) -> None:
        super().__init__()
        self._persona = persona
        self._armed = True  # may we fire a filler for the current turn?

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, UserStartedSpeakingFrame):
            # New turn beginning — re-arm so the next end-of-turn gets a filler.
            self._armed = True
        elif isinstance(frame, BotStartedSpeakingFrame):
            # The real reply (or the filler) is now audible; don't stack another.
            self._armed = False
        elif isinstance(frame, UserStoppedSpeakingFrame) and self._armed:
            self._armed = False
            line = self._persona.pick_filler()
            logger.debug(f"FillerInjector: emitting filler {line!r}")
            # Push the filler downstream toward the TTS, ahead of the LLM output.
            await self.push_frame(TTSSpeakFrame(line), FrameDirection.DOWNSTREAM)

        # Always forward the original frame so the pipeline keeps flowing.
        await self.push_frame(frame, direction)
