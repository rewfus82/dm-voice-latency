"""The latency-masking core: concurrent filler + real response.

When a turn ends, `handle_turn` launches two producers at once:

    filler path :  pick instant filler line -> TTS  (fast, ~0.12s)
    response path: gate -> retrieve -> LLM -> TTS  (slow, ~1.0s+, streamed)

Both feed audio segments into a single `Mouth` (the assistant can only say one thing
at a time). The filler segment arrives first and starts playing almost
immediately, so the *perceived* dead air collapses from ~1s to ~0.15s. The real
work didn't get faster — we hid it behind something natural to say.

Set `use_filler=False` to get the naive pipeline for an A/B comparison.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from time import perf_counter

from . import personas
from .mock_services import Audio, FillerService, MockLLM, MockTTS


@dataclass
class Segment:
    label: str          # "filler" or "response"
    audio: Audio


@dataclass
class Report:
    used_filler: bool
    first_onset: float                       # seconds from turn-end to first audio
    events: list[tuple[str, float, str]] = field(default_factory=list)

    @property
    def perceived_dead_air(self) -> float:
        return self.first_onset


class Mouth:
    """Serial audio sink. Plays segments in arrival order and timestamps onsets.

    `speak` is an optional async callable (text) -> None for real audio. Without
    it, the Mouth sleeps for each segment's estimated utterance length so the
    timeline still reflects a real speaking assistant.
    """

    def __init__(self, speak=None) -> None:
        self._speak = speak
        self._queue: asyncio.Queue[Segment | None] = asyncio.Queue()
        self._t0 = 0.0
        self.first_onset: float | None = None
        self.events: list[tuple[str, float, str]] = []

    def reset(self, t0: float) -> None:
        self._t0 = t0
        self._queue = asyncio.Queue()
        self.first_onset = None
        self.events = []

    async def enqueue(self, seg: Segment) -> None:
        await self._queue.put(seg)

    async def close(self) -> None:
        await self._queue.put(None)

    async def run(self) -> None:
        while True:
            seg = await self._queue.get()
            if seg is None:
                break
            onset = perf_counter() - self._t0
            if self.first_onset is None:
                self.first_onset = onset
            self.events.append((seg.label, onset, seg.audio.text))
            if self._speak is not None:
                await self._speak(seg.audio.text)
            else:
                await asyncio.sleep(seg.audio.est_seconds)


class Orchestrator:
    def __init__(
        self,
        persona: personas.Persona,
        *,
        mouth: Mouth,
        llm: MockLLM | None = None,
        tts: MockTTS | None = None,
        filler: FillerService | None = None,
        use_filler: bool = True,
    ) -> None:
        self.persona = persona
        self.mouth = mouth
        self.llm = llm or MockLLM()
        self.tts = tts or MockTTS()
        self.filler = filler or FillerService()
        self.use_filler = use_filler

    async def handle_turn(self, transcript: str) -> Report:
        """Drive one full turn, returning timing telemetry."""
        t0 = perf_counter()
        self.mouth.reset(t0)
        mouth_task = asyncio.create_task(self.mouth.run())

        producers = [asyncio.create_task(self._response_path(transcript))]
        if self.use_filler:
            # Filler is launched first AND is faster, so it always reaches the
            # Mouth ahead of the real response — preserving "stall, then answer".
            producers.insert(0, asyncio.create_task(self._filler_path()))

        await asyncio.gather(*producers)
        await self.mouth.close()
        await mouth_task

        return Report(
            used_filler=self.use_filler,
            first_onset=self.mouth.first_onset or 0.0,
            events=self.mouth.events,
        )

    async def _filler_path(self) -> None:
        audio = await self.filler.synth(self.persona)
        await self.mouth.enqueue(Segment("filler", audio))

    async def _response_path(self, transcript: str) -> None:
        if not await self.llm.gate(transcript):
            return
        context = await self.llm.retrieve(transcript)
        async for sentence in self.llm.stream(self.persona, transcript, context):
            audio = await self.tts.synth(sentence)
            await self.mouth.enqueue(Segment("response", audio))
