"""Live voice assistant — speak into your mic, an assistant talks back.

This is the real-time counterpart to the offline demo. It wires a Pipecat
pipeline on your local mic + speakers:

    mic ─▶ Deepgram STT ─▶ FillerInjector ─▶ Claude ─▶ ElevenLabs TTS ─▶ speaker
                              │
                    instant filler masks Claude's latency

Requires a 3.13 virtualenv with `pip install -r requirements.txt` and a .env with
ANTHROPIC_API_KEY, DEEPGRAM_API_KEY, ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID.
See the README. (The offline `demo_simulated.py` needs none of this.)

NOTE: exact Pipecat 1.3 import paths / signatures are verified against the
installed package — see the comments where a name was confirmed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dm_assistant import assistant
from dm_assistant.filler import FillerInjector, TranscriptHolder, TranscriptTap
from dm_assistant.half_duplex import HalfDuplexGate

# --- Pipecat imports (verified against installed pipecat) ----------------------
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import TTSUpdateSettingsFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineParams, PipelineWorker
from pipecat.workers.runner import WorkerRunner
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams


REPO_ROOT = Path(__file__).resolve().parent.parent


def require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        sys.exit(
            f"{name} is not set. Add it to {REPO_ROOT / '.env'} "
            "(copy .env.example if you haven't), then re-run."
        )
    return value


def _int_env(name: str) -> int | None:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else None


def list_audio_devices() -> None:
    """Print PyAudio devices so you can pick AUDIO_OUTPUT_DEVICE / AUDIO_INPUT_DEVICE."""
    import pyaudio

    pa = pyaudio.PyAudio()
    try:
        try:
            di = pa.get_default_input_device_info()
            do = pa.get_default_output_device_info()
            print(f"default input : [{di['index']}] {di['name']}")
            print(f"default output: [{do['index']}] {do['name']}\n")
        except Exception:
            pass
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            kind = (
                "in/out" if d["maxInputChannels"] and d["maxOutputChannels"]
                else "in" if d["maxInputChannels"]
                else "out"
            )
            print(f"  [{i:2}] {kind:6} {d['name']}")
    finally:
        pa.terminate()
    print("\nSet AUDIO_OUTPUT_DEVICE / AUDIO_INPUT_DEVICE in .env to a number above.")


async def main() -> None:
    # Load .env from the repo root so it works no matter where you run from.
    load_dotenv(REPO_ROOT / ".env")

    persona = assistant.ASSISTANT
    model = os.getenv("LLM_MODEL", "claude-opus-4-8")
    # The filler uses a small, fast model so the "thinking" beat is
    # near-instant; the real reply uses the bigger LLM_MODEL above.
    filler_model = os.getenv("FILLER_MODEL", "claude-haiku-4-5")
    anthropic_key = require("ANTHROPIC_API_KEY")

    # Pick specific mic/speaker by index (see `--list-devices`), or fall back to
    # the Windows default. Routing output here is how you send the voice to your
    # headset vs. desktop speakers.
    in_idx = _int_env("AUDIO_INPUT_DEVICE")
    out_idx = _int_env("AUDIO_OUTPUT_DEVICE")
    transport = LocalAudioTransport(
        LocalAudioTransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            # Silero VAD is what enables barge-in: it detects you talking over
            # the assistant so the pipeline can stop it mid-sentence.
            vad_analyzer=SileroVADAnalyzer(),
            input_device_index=in_idx,
            output_device_index=out_idx,
        )
    )

    stt = DeepgramSTTService(
        api_key=require("DEEPGRAM_API_KEY"),
        # nova-3 = strong, low-latency streaming STT. (Swap in DeepgramFluxSTTService
        # from pipecat.services.deepgram.flux for semantic turn detection later.)
    )

    # The assistant brain. We deliberately leave temperature unset: it is removed on
    # claude-opus-4-8 (a 400 error). Pipecat keeps it as Anthropic's NOT_GIVEN
    # sentinel and omits it, so this is safe. Replies are short and latency-
    # sensitive, so thinking stays off — the filler covers the gap, not reasoning.
    llm = AnthropicLLMService(
        api_key=anthropic_key,
        settings=AnthropicLLMService.Settings(model=model, max_tokens=256),
    )

    # Start with the Jarvis-ish default voice unless .env overrides it. The user
    # can change voice mid-conversation via the set_voice tool.
    starting_voice = os.getenv("ELEVENLABS_VOICE_ID") or assistant.default_voice_id()
    tts = ElevenLabsTTSService(
        api_key=require("ELEVENLABS_API_KEY"),
        settings=ElevenLabsTTSService.Settings(
            voice=starting_voice,
            model="eleven_turbo_v2_5",  # low time-to-first-byte
        ),
    )

    # System prompt makes it a generic, speakable voice assistant that adapts its
    # talking style on request; tools() exposes set_voice so it can change voice.
    context = LLMContext(
        messages=[{"role": "system", "content": assistant.build_system_prompt()}],
        tools=assistant.tools(),
    )
    aggregators = LLMContextAggregatorPair(context)

    # set_voice handler: when the model calls the tool, push a settings frame
    # downstream to the TTS so the next thing spoken uses the new voice.
    async def handle_set_voice(params):
        name = str(params.arguments.get("voice", ""))
        voice_id = assistant.voice_id_for(name)
        if not voice_id:
            await params.result_callback({"error": f"unknown voice: {name}"})
            return
        logger.debug(f"set_voice -> {name} ({voice_id})")
        await params.llm.push_frame(
            TTSUpdateSettingsFrame(
                delta=ElevenLabsTTSService.Settings(voice=voice_id), service=tts
            ),
            FrameDirection.DOWNSTREAM,
        )
        await params.result_callback({"status": f"voice changed to {name}"})

    llm.register_function("set_voice", handle_set_voice)

    # The tap (after STT) records your words; the filler (before TTS) reads
    # them. Contextual reactions are opt-in (FILLER_CONTEXTUAL=1) because they add a
    # small gap before the filler; by default the filler is an instant canned beat.
    holder = TranscriptHolder()
    contextual = os.getenv("FILLER_CONTEXTUAL", "0").lower() in ("1", "true", "yes")
    # Half-duplex: mute the mic while the assistant speaks so it can't hear itself
    # on open speakers. Disables barge-in (you can't interrupt it).
    half_duplex = os.getenv("HALF_DUPLEX", "0").lower() in ("1", "true", "yes")
    filler = FillerInjector(
        persona,
        holder=holder,
        api_key=anthropic_key,
        model=filler_model,
        contextual=contextual,
    )

    stages = [transport.input()]            # mic in (+ VAD for barge-in)
    if half_duplex:
        stages.append(HalfDuplexGate())     # mute mic while assistant speaks
    stages += [
        stt,                     # speech -> text
        TranscriptTap(holder),   # record your words for the filler
        aggregators.user(),      # record the user's turn
        llm,                     # Claude streams the real reply
        filler,                  # occasional filler, ahead of LLM audio
        tts,                     # text -> speech
        transport.output(),      # speaker out
        aggregators.assistant(),  # record the assistant's turn
    ]
    pipeline = Pipeline(stages)

    # Barge-in (interrupt the assistant by talking over it) needs the mic live
    # while it speaks — which is exactly what causes self-talk on open speakers.
    # So half-duplex turns interruptions off.
    worker = PipelineWorker(
        pipeline, params=PipelineParams(allow_interruptions=not half_duplex)
    )

    mode = "half-duplex (no barge-in)" if half_duplex else "full-duplex (barge-in on)"
    print(f"Voice assistant  |  brain: {model}  |  {mode}")
    print(f"mic: device {in_idx if in_idx is not None else 'default'}  |  "
          f"speaker: device {out_idx if out_idx is not None else 'default'} "
          f"(run with --list-devices to see options)")
    print("Speak into your mic. Tell me how to talk, or ask me to change my voice.")
    print("Ctrl+C to stop.\n")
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
