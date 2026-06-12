"""Generic voice assistant: persona is set by conversation, voice by a tool.

Replaces the DM/NPC framing. The user can say things like "talk to me like a
female lawyer with a stern voice" and the assistant will both (a) adopt that
persona in its words — that's just the model following an in-context instruction —
and (b) call the ``set_voice`` tool to switch to a matching voice.
"""

from __future__ import annotations

from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema

from . import personas

# Generic "thinking" fillers — plain, speakable, no persona flavor.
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

# name -> (ElevenLabs voice id, short vibe). Curated from the standard voice
# library so the model can match a request to a voice. The vibes are what the
# model reads to choose (e.g. "soft" -> Lily, "stern woman" -> Sarah).
VOICES: dict[str, tuple[str, str]] = {
    "Roger":   ("CwhRBWXzGAHq8TQ4Fs17", "male, laid-back, casual"),
    "Brian":   ("nPczCjzI2devNBz1zQrb", "male, deep, resonant, calm"),
    "George":  ("JBFqnCBsd6RMkjVDRZzb", "male, warm storyteller"),
    "Bill":    ("pqHfZKP75CvOlQylNhV4", "male, older, wise"),
    "Eric":    ("cjVigY5qzO86Huf0OWal", "male, smooth, trustworthy"),
    "Sarah":   ("EXAVITQu4vr4xnSDxMaL", "female, mature, confident, stern"),
    "Matilda": ("XrExE9yKIg1WjnnlVkGX", "female, professional, crisp"),
    "Alice":   ("Xb7hH8MSUJpSbSDYk0k2", "female, clear, friendly"),
    "Jessica": ("cgSgspJ2msm6clMCkdW9", "female, playful, bright, warm"),
    "Lily":    ("pFZP5JQG7iQjIQuC4Bku", "female, soft, velvety"),
    "River":   ("SAz9YHcvj6GT2YYXdXww", "neutral, relaxed"),
}

# A lightweight persona for the FillerInjector (it only reads name/style/fillers).
ASSISTANT = personas.Persona(
    key="assistant",
    name="the assistant",
    style="a warm, natural conversational partner",
    fillers=ASSISTANT_FILLERS,
    lore="",
)


def voice_id_for(name: str) -> str | None:
    """Look up a voice id by name, case-insensitively."""
    for n, (vid, _vibe) in VOICES.items():
        if n.lower() == name.strip().lower():
            return vid
    return None


def _voice_catalog() -> str:
    return "\n".join(f"- {n}: {vibe}" for n, (_id, vibe) in VOICES.items())


def build_system_prompt() -> str:
    return (
        "You are a friendly, helpful voice assistant having a spoken, back-and-forth "
        "conversation with one person.\n\n"
        "Speaking style:\n"
        "- Your words are read aloud by a speech synthesizer. Output ONLY natural, "
        "speakable prose — no markdown, no bullet lists, no code blocks, no emoji, and no "
        "stage directions.\n"
        "- Keep replies short and conversational, the way a person actually talks — usually "
        "one to three sentences. Ask a natural follow-up when it fits.\n\n"
        "Adapting on request:\n"
        "- If the user tells you HOW to talk — a tone, persona, attitude, accent, or "
        "verbosity (e.g. 'talk like a stern lawyer', 'be more casual', 'keep it brief') — "
        "adopt that style for the rest of the conversation, until they change it again.\n"
        "- If their request also implies a different kind of VOICE (e.g. 'a soft voice', 'a "
        "stern woman', 'something deeper', 'a British-sounding voice'), ALSO call the "
        "set_voice tool, choosing the catalog voice whose description best matches. After "
        "switching, give a brief spoken acknowledgement in your new style.\n\n"
        "Available voices:\n" + _voice_catalog()
    )


def tools() -> ToolsSchema:
    """The tool schema exposing set_voice to the model."""
    return ToolsSchema(
        standard_tools=[
            FunctionSchema(
                name="set_voice",
                description=(
                    "Switch the assistant's speaking voice. Call this whenever the user asks "
                    "for a different kind of voice — gender, tone, accent, softness, "
                    "sternness, depth. Choose the voice whose description best matches."
                ),
                properties={
                    "voice": {
                        "type": "string",
                        "enum": list(VOICES.keys()),
                        "description": "The voice to switch to, from the catalog.",
                    }
                },
                required=["voice"],
            )
        ]
    )
