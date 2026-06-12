"""REFERENCE: the same filler-masking pattern on a real Pipecat pipeline.

This file is illustrative — it shows where real providers and the concurrent
filler plug in. It needs `pip install -r requirements.txt` and API keys
(DEEPGRAM_API_KEY, your LLM key, CARTESIA_API_KEY) to run, and a Pipecat
transport (e.g. a LiveKit/Daily room or local audio). The orchestration idea is
identical to `dm_assistant.orchestrator`: on turn-end, emit an instant filler
while the real STT→LLM→TTS response streams in behind it.

Docs: https://docs.pipecat.ai  /  https://docs.livekit.io/agents
"""

from __future__ import annotations

import os
import random

# These imports are intentionally guarded so the file can live in the repo
# without the heavy deps installed; the demo you actually run is
# `src/demo_simulated.py`.
try:
    from pipecat.frames.frames import TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask
    from pipecat.processors.frame_processor import FrameProcessor
    from pipecat.services.cartesia.tts import CartesiaTTSService
    from pipecat.services.deepgram.stt import DeepgramSTTService
    # Swap for your provider; the pattern is provider-agnostic.
    from pipecat.services.openai.llm import OpenAILLMService
    _PIPECAT_AVAILABLE = True
except ImportError:  # pragma: no cover - reference module
    _PIPECAT_AVAILABLE = False


FILLERS = ("Hmm. Let me think...", "Aye, well...", "Now there's a question.")


class FillerInjector(FrameProcessor):
    """On user-stopped-speaking, immediately push a filler TTS frame downstream
    so the NPC makes a sound while the LLM is still producing the real reply.

    In a real build you'd gate this (only fire if the turn is addressed to the
    NPC and turn-detection confidence is high) and keep fillers short so a
    barge-in over them feels natural. See docs/architecture.md.
    """

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        # Pseudo: react to your transport's "user stopped speaking" event.
        if getattr(frame, "user_stopped_speaking", False):
            await self.push_frame(TTSSpeakFrame(random.choice(FILLERS)))
        await self.push_frame(frame, direction)


def build_pipeline():
    if not _PIPECAT_AVAILABLE:
        raise RuntimeError(
            "Pipecat not installed. This module is a reference sketch; run "
            "`python src/demo_simulated.py` for the working experiment."
        )
    stt = DeepgramSTTService(api_key=os.environ["DEEPGRAM_API_KEY"])
    llm = OpenAILLMService(api_key=os.environ["OPENAI_API_KEY"], model="gpt-4.1")
    tts = CartesiaTTSService(api_key=os.environ["CARTESIA_API_KEY"], voice_id="...")

    # transport (mic/speaker or a LiveKit/Daily room) goes at both ends.
    return Pipeline([
        # transport.input(),
        stt,
        FillerInjector(),   # instant in-character stall
        llm,                # real reasoned response (replace with your LangGraph node)
        tts,
        # transport.output(),
    ])


async def main():  # pragma: no cover - reference
    task = PipelineTask(build_pipeline())
    await PipelineRunner().run(task)


if __name__ == "__main__":
    raise SystemExit(
        "Reference module — see docstring. Run: python src/demo_simulated.py"
    )
