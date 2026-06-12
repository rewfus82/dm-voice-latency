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
    # A few lines of world knowledge this NPC can draw on. In v1 this stands in
    # for the MCP lore/rules server (a later milestone); the live agent folds it
    # into the system prompt so Claude has something concrete to say.
    lore: str = ""

    def pick_filler(self, rng: random.Random | None = None) -> str:
        rng = rng or random
        return rng.choice(self.fillers)

    def system_prompt(self) -> str:
        """The instruction handed to Claude so it stays in character AND speakable.

        The reply is going straight to text-to-speech, so we forbid anything that
        reads badly aloud — markdown, stage directions, bullet lists — and keep it
        short, the way a person actually answers across a table.
        """
        return (
            f"You are {self.name}, {self.style}. You are an NPC at a tabletop "
            f"role-playing game, speaking directly to a player.\n\n"
            f"What you know:\n{self.lore}\n\n"
            "Rules for every reply:\n"
            "- Stay fully in character. Never break the fourth wall or mention being an AI.\n"
            "- Your words are spoken aloud by a voice synthesizer. Output ONLY speakable "
            "prose — no markdown, no asterisked stage directions, no bullet lists, no emoji.\n"
            "- Keep it short: one to three sentences, the way a person answers in conversation.\n"
            "- If you don't know something, say so in character rather than inventing canon."
        )


OLD_TOM = Persona(
    key="tom",
    name="Old Tom (tavern keeper)",
    style=(
        "a grizzled, weary tavern keeper in a frontier town; speaks plainly, "
        "knows the local gossip, distrusts outsiders but warms up for coin"
    ),
    # Clean fallback lines (spoken aloud — no stage directions). The live agent
    # prefers a contextual filler and only uses these when that call is slow/fails.
    fillers=(
        "Hmm. Let me think.",
        "Aye, well now.",
        "Now there's a question.",
        "Let me see.",
        "Hm. Hard to say.",
        "Give me a moment.",
        "Well now.",
        "Let me think on that.",
    ),
    lore=(
        "- The town is Hollowmere, a frontier trading post on the edge of the Thornwood.\n"
        "- The old mine to the north was closed after a cave-in killed six men; "
        "the lower shafts were never cleared, and goblins moved in last winter.\n"
        "- You distrust the new militia captain, Vane, who drinks here but never pays.\n"
        "- Rumor: a merchant named Aldous went missing on the north road two weeks ago."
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
        "Let me consider.",
        "Ah. That.",
        "Hm. Interesting.",
        "Let me consult what I know.",
        "Give me a moment.",
    ),
    lore=(
        "- You serve at the court of Hollowmere and advise on matters arcane.\n"
        "- The ley-lines beneath the northern mine were disturbed by the cave-in; "
        "you suspect that, not goblins, is why livestock have gone strange.\n"
        "- You keep a warded library and dislike sharing its secrets cheaply.\n"
        "- Rumor: the missing merchant Aldous bought reagents from you before he vanished."
    ),
)

PERSONAS = {p.key: p for p in (OLD_TOM, SYBIL)}
