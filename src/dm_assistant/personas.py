"""The assistant's persona and its bank of "thinking" filler utterances.

The filler bank is the heart of the masking trick: these are things the assistant
can say *instantly* (pre-written, zero generation cost) while the real, reasoned
response is still being produced underneath.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Persona:
    key: str
    name: str
    # One-line description of voice/manner, used to prompt a contextual filler.
    style: str
    # Instant "I'm thinking" utterances. Keep them SHORT and non-committal so that
    # if the speaker keeps talking (a false turn-end), they can be barged over
    # without it feeling like a real interruption.
    fillers: tuple[str, ...]

    def pick_filler(self, rng: random.Random | None = None) -> str:
        return (rng or random).choice(self.fillers)


# Generic, speakable "thinking" fillers — no persona flavor.
ASSISTANT_FILLERS = (
    "Hmm, let me think.",
    "One sec.",
    "Let me see.",
    "Good question.",
    "Right, so.",
    "Okay, so.",
    "Let me think about that.",
    "Hmm.",
)

ASSISTANT = Persona(
    key="assistant",
    name="the assistant",
    style="a warm, natural conversational partner",
    fillers=ASSISTANT_FILLERS,
)

PERSONAS = {ASSISTANT.key: ASSISTANT}
