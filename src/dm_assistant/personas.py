"""NPC personas, each with its own bank of in-character filler utterances.

The filler bank is the heart of the masking trick: these are things the NPC can
say *instantly* (pre-written, zero generation cost) while the real, reasoned
response is still being produced underneath. Because they're written in voice,
they read as character flavor rather than as a system stalling.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Persona:
    key: str            # short CLI handle, e.g. "tom"
    name: str
    # One-line description used to prompt the real LLM (see mock_services).
    style: str
    # Instant, in-character "I'm thinking" utterances. Keep them SHORT and
    # non-committal so that if the player keeps talking (a false turn-end), the
    # NPC can be barged over without it feeling like a real interruption.
    fillers: tuple[str, ...]

    def pick_filler(self, rng: random.Random | None = None) -> str:
        rng = rng or random
        return rng.choice(self.fillers)


OLD_TOM = Persona(
    key="tom",
    name="Old Tom (tavern keeper)",
    style=(
        "a grizzled, weary tavern keeper in a frontier town; speaks plainly, "
        "knows the local gossip, distrusts outsiders but warms up for coin"
    ),
    fillers=(
        "Hmm. Let me think...",
        "Aye, well...",
        "Now there's a question.",
        "*wipes down a mug* ...",
        "Heh. You don't hear that one often.",
    ),
)

SYBIL = Persona(
    key="sybil",
    name="Sybil (court wizard)",
    style=(
        "an aloof, precise court wizard; speaks in measured, slightly archaic "
        "sentences; values knowledge and dislikes wasting words"
    ),
    fillers=(
        "A moment.",
        "Mm. Curious.",
        "Let me consult what I know...",
        "Ah. That.",
        "*adjusts spectacles* ...",
    ),
)

PERSONAS = {p.key: p for p in (OLD_TOM, SYBIL)}
