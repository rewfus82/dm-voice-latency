"""A/B demo: feel the latency-masking effect, no API keys required.

Runs the SAME transcript twice through the orchestrator:
    1. NAIVE  — no filler; the NPC is silent until the real answer is ready.
    2. MASKED — filler + real answer run concurrently.

Prints a timeline for each and the headline number: perceived dead air (time
from the player finishing to the NPC making ANY sound).

Usage:
    python src/demo_simulated.py                 # print-only timing
    python src/demo_simulated.py --audio         # also speak via Windows SAPI
    python src/demo_simulated.py --npc sybil --say "What of the northern mine?"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dm_assistant import personas
from dm_assistant.audio_sapi import SapiSpeaker
from dm_assistant.orchestrator import Mouth, Orchestrator, Report


def render(report: Report) -> str:
    lines = []
    for label, onset, text in report.events:
        tag = "FILLER  " if label == "filler" else "response"
        lines.append(f"    [{onset:5.2f}s] {tag} | {text}")
    return "\n".join(lines)


async def run_once(persona, transcript, *, use_filler, speak) -> Report:
    mouth = Mouth(speak=speak)
    orch = Orchestrator(persona, mouth=mouth, use_filler=use_filler)
    return await orch.handle_turn(transcript)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--npc", default="tom", choices=sorted(personas.PERSONAS))
    ap.add_argument("--say", default="Barkeep, what do you know about the old mine to the north?")
    ap.add_argument("--audio", action="store_true", help="speak aloud via Windows SAPI")
    args = ap.parse_args()

    persona = personas.PERSONAS[args.npc]

    speaker = None
    speak = None
    if args.audio:
        speaker = SapiSpeaker()
        if speaker.available:
            await speaker.start()
            speak = speaker.speak
        else:
            print("(SAPI unavailable on this platform; running print-only.)\n")

    print(f"NPC: {persona.name}")
    print(f'Player: "{args.say}"\n')

    try:
        for use_filler in (False, True):
            mode = "MASKED (filler + response)" if use_filler else "NAIVE (response only)"
            print(f"=== {mode} ===")
            report = await run_once(persona, args.say, use_filler=use_filler, speak=speak)
            print(render(report))
            print(f"    -> perceived dead air: {report.perceived_dead_air:.2f}s\n")
    finally:
        if speaker is not None and speaker.available:
            await speaker.close()


if __name__ == "__main__":
    asyncio.run(main())
