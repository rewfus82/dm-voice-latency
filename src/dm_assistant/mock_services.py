"""Mock STT / LLM / TTS services with *realistic* latency.

These stand in for real providers (Deepgram, an LLM, Cartesia/ElevenLabs) so the
experiment runs with zero API keys. The numbers below are deliberately in the
ballpark of real streaming services so the masking effect you hear matches what
you'd feel in production. Swap any of these for a real client and the
orchestrator does not change — that's the point of the experiment.

Latency knobs (seconds), tuned to public benchmarks circa 2026:
    FILLER_SYNTH_TTFB   ~0.12   pre-written line, only TTS time-to-first-byte
    GATE_LATENCY        ~0.08   small/cheap "is this for me?" classifier
    RETRIEVE_LATENCY    ~0.15   MCP / vector lookup of lore + rules
    LLM_TTFT            ~0.55   real LLM time-to-first-token
    TTS_TTFB            ~0.30   neural TTS time-to-first-byte, per sentence
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from . import personas

FILLER_SYNTH_TTFB = 0.12
GATE_LATENCY = 0.08
RETRIEVE_LATENCY = 0.15
LLM_TTFT = 0.55
LLM_INTER_SENTENCE = 0.18
TTS_TTFB = 0.30


@dataclass
class Audio:
    """A synthesized audio segment. `text` is what the SAPI backend speaks;
    `est_seconds` is how long it would take to utter (used in print-only mode)."""

    text: str
    est_seconds: float

    @classmethod
    def of(cls, text: str) -> "Audio":
        words = max(1, len(text.split()))
        return cls(text=text, est_seconds=round(words * 0.38, 2))


# --- Scripted "knowledge base" so the demo is coherent without a real LLM. -----
# Keyed loosely by topic word found in the transcript.
_SCRIPTED = {
    "rainbow": (
        "A rainbow forms when sunlight passes through raindrops. "
        "Each drop bends the light and splits it into its colors. "
        "You see the result as an arc directly opposite the sun. "
        "A double rainbow appears when the light reflects twice inside the drops."
    ),
    "default": (
        "That's a good question. "
        "I don't have a prepared answer queued up for it here. "
        "But I can look into it and walk you through it."
    ),
}


class FillerService:
    """Instant stall audio."""

    async def synth(self, persona: personas.Persona) -> Audio:
        line = persona.pick_filler()
        await asyncio.sleep(FILLER_SYNTH_TTFB)
        return Audio.of(line)


class MockLLM:
    """Streams a response sentence-by-sentence, so TTS can start on sentence 1
    instead of waiting for the whole reply (clause-level streaming)."""

    async def gate(self, transcript: str) -> bool:
        """Is this turn actually addressed to the assistant? Cheap and fast."""
        await asyncio.sleep(GATE_LATENCY)
        return True  # demo always answers; real gate would classify

    async def retrieve(self, transcript: str) -> str:
        await asyncio.sleep(RETRIEVE_LATENCY)
        for key, text in _SCRIPTED.items():
            if key != "default" and key in transcript.lower():
                return text
        return _SCRIPTED["default"]

    async def stream(self, persona: personas.Persona, transcript: str, context: str):
        await asyncio.sleep(LLM_TTFT)  # time-to-first-token
        sentences = re.findall(r"[^.!?]+[.!?]", context) or [context]
        for i, sentence in enumerate(sentences):
            if i:
                await asyncio.sleep(LLM_INTER_SENTENCE)
            yield sentence.strip()


class MockTTS:
    async def synth(self, text: str) -> Audio:
        await asyncio.sleep(TTS_TTFB)
        return Audio.of(text)
