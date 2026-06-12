"""Grok speech-to-speech mode — the faster, single-model alternative.

One `GrokRealtimeLLMService` replaces the cascaded agent's whole STT + Claude + TTS
trio: audio goes in, audio comes out, from one model over a WebSocket, with sub-1s
time-to-first-audio. Because there's barely a gap, there's nothing to mask — no
filler, no Deepgram, no ElevenLabs.

What carries over: you still reshape how it talks by just asking ("be more casual",
"like a stern lawyer") — that's in-conversation. What changes: the brain is Grok and
the voice is one of Grok's (Ara/Rex/Sal/Eve/Leo), set via GROK_VOICE; the ElevenLabs
set_voice tool and the latency-masking don't apply here.

Needs XAI_API_KEY in .env. Run:
    python src/grok_agent.py                 # talk to it
    python src/grok_agent.py --list-devices  # pick a mic/speaker
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dm_assistant import assistant
from dm_assistant.half_duplex import HalfDuplexGate

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineParams, PipelineWorker
from pipecat.workers.runner import WorkerRunner
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.services.xai.realtime import events
from pipecat.services.xai.realtime.events import SessionProperties
from pipecat.services.xai.realtime.llm import GrokRealtimeLLMService
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

# Reuse the cascaded agent's small runtime helpers (importing it has no side effects).
from pipecat_agent import REPO_ROOT, _int_env, list_audio_devices, require

GROK_VOICES = ("Ara", "Rex", "Sal", "Eve", "Leo")


class _GrokRealtimeFixed(GrokRealtimeLLMService):
    """Workaround for Pipecat 1.3.0 vs. xAI's current realtime protocol.

    Pipecat sends the initial ``session.update`` only when it receives a
    ``conversation.created`` event, but xAI's server doesn't emit one. Without that
    update the session never becomes "ready" (so it won't respond) and our
    instructions/voice are never applied — you get the default ``ara`` voice and an
    empty prompt. So we send the ``session.update`` ourselves shortly after connecting.
    """

    def __init__(
        self, *, api_key: str, session_properties, model: str = "grok-voice-latest", **kwargs
    ) -> None:
        super().__init__(
            api_key=api_key,
            settings=GrokRealtimeLLMService.Settings(
                session_properties=session_properties, model=model
            ),
            **kwargs,
        )
        self._initial_sp = session_properties
        self._first_audio_logged = False

    async def _connect(self) -> None:
        was_connected = self._websocket is not None
        await super()._connect()
        if self._websocket and not was_connected and self._initial_sp is not None:
            self.create_task(self._kick_session_update())

    async def _kick_session_update(self) -> None:
        await asyncio.sleep(0.5)  # let the server's session.created arrive first
        try:
            await self.send_client_event(events.SessionUpdateEvent(session=self._initial_sp))
            # We've done the session setup ourselves, so clear the gate that
            # normally clears on `conversation.created` (which xAI doesn't send).
            # Without this, _send_user_audio() drops every mic frame and the
            # server never hears you.
            self._llm_needs_conversation_setup = False
            logger.info(f"GROK DIAG: sent session.update (voice={self._initial_sp.voice}); audio gate opened")
        except Exception as e:
            logger.warning(f"GROK DIAG: session.update send FAILED: {e}")

    async def _handle_evt_session_updated(self, evt) -> None:
        # If we see this, the server accepted our update and the session is ready.
        logger.info("GROK DIAG: session.updated received — session is READY.")
        await super()._handle_evt_session_updated(evt)

    async def _send_user_audio(self, frame) -> None:
        if not self._first_audio_logged and not self._llm_needs_conversation_setup:
            self._first_audio_logged = True
            logger.info("GROK DIAG: first user audio sent to server (mic -> Grok working)")
        await super()._send_user_audio(frame)


async def main() -> None:
    load_dotenv(REPO_ROOT / ".env")

    voice = os.getenv("GROK_VOICE", "Leo")
    if voice not in GROK_VOICES:
        print(f"GROK_VOICE={voice!r} not in {GROK_VOICES}; using 'Leo'.")
        voice = "Leo"

    in_idx = _int_env("AUDIO_INPUT_DEVICE")
    out_idx = _int_env("AUDIO_OUTPUT_DEVICE")
    half_duplex = os.getenv("HALF_DUPLEX", "0").lower() in ("1", "true", "yes")

    transport = LocalAudioTransport(
        LocalAudioTransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            vad_analyzer=SileroVADAnalyzer(),
            input_device_index=in_idx,
            output_device_index=out_idx,
        )
    )

    # One service in place of STT + LLM + TTS. Persona/style live in instructions;
    # voice is fixed for the session (Grok's own voices).
    grok = _GrokRealtimeFixed(
        api_key=require("XAI_API_KEY"),
        session_properties=SessionProperties(
            instructions=assistant.base_instructions(),
            voice=voice,
        ),
    )

    context = LLMContext()
    aggregators = LLMContextAggregatorPair(context)

    stages = [transport.input()]
    if half_duplex:
        stages.append(HalfDuplexGate())  # don't let it hear itself on open speakers
    stages += [
        aggregators.user(),
        grok,                # audio in -> audio out (speech-to-speech)
        transport.output(),
        aggregators.assistant(),
    ]
    pipeline = Pipeline(stages)

    worker = PipelineWorker(
        pipeline, params=PipelineParams(allow_interruptions=not half_duplex)
    )

    mode = "half-duplex (no barge-in)" if half_duplex else "full-duplex (barge-in on)"
    print(f"Grok speech-to-speech  |  voice: {voice}  |  {mode}")
    print(f"mic: device {in_idx if in_idx is not None else 'default'}  |  "
          f"speaker: device {out_idx if out_idx is not None else 'default'}")
    print("Speak into your mic. Tell me how to talk. Ctrl+C to stop.\n")
    runner = WorkerRunner()
    await runner.add_workers(worker)
    await runner.run()


if __name__ == "__main__":
    import asyncio

    if "--list-devices" in sys.argv:
        list_audio_devices()
    else:
        try:
            asyncio.run(main())
        except KeyboardInterrupt:
            print("\nbye.")
