"""HalfDuplexGate — mute the mic while the assistant is speaking.

On open speakers, the mic hears the assistant's own voice, the STT transcribes it,
and the assistant replies to itself (an echo/feedback loop). True echo cancellation
needs the playback signal as a reference, which a simple local mic/speaker setup
doesn't provide. The pragmatic fix is to go *half-duplex*: stop listening while the
assistant talks (plus a short tail for the speakers to settle), so it never hears
itself. The tradeoff is no barge-in — you can't interrupt it mid-sentence.

Place this right after ``transport.input()``. The output transport pushes
``BotStartedSpeakingFrame`` / ``BotStoppedSpeakingFrame`` upstream, so the gate
sees when the assistant is talking. While muted it swallows mic audio and the VAD
speaking frames so nothing reaches the STT; everything else flows through.
"""

from __future__ import annotations

from time import monotonic

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# Frames dropped while muted (mic audio + VAD's user-speaking signals).
_MUTED_DROP = (InputAudioRawFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame)


class HalfDuplexGate(FrameProcessor):
    def __init__(self, cooldown_secs: float = 0.4) -> None:
        super().__init__()
        self._bot_speaking = False
        self._unmute_at = 0.0
        self._cooldown = cooldown_secs

    def _muted(self) -> bool:
        return self._bot_speaking or monotonic() < self._unmute_at

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, BotStartedSpeakingFrame):
            self._bot_speaking = True
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            self._unmute_at = monotonic() + self._cooldown  # let the speakers settle

        if self._muted() and isinstance(frame, _MUTED_DROP):
            return  # swallow it — the STT never hears the assistant's own voice

        await self.push_frame(frame, direction)
