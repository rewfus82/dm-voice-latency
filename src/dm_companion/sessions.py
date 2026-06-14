"""Sessions & cross-session memory (Phase 2).

A "session" is one run of the bot. Phase 1 already writes every finalized utterance
to campaigns/<name>/sessions/<stamp>.jsonl. Here we:
  - turn a finished session log into a structured **recap** (recaps/<stamp>.md), and
  - load the most recent recap(s) as **memory** injected into the next session's system
    prompt ("Previously in this campaign…"), so it carries context forward.
"""

from __future__ import annotations

import json
from pathlib import Path

from .campaign import Campaign
from .transcript import Utterance

RECAP_SYSTEM = (
    "You are the archivist for a tabletop RPG campaign. You are given one session's "
    "speaker-labeled transcript. Write a concise recap FOR THE DUNGEON MASTER in Markdown, "
    "using only these sections (omit a section if nothing applies):\n"
    "## Summary — 2-4 sentences of what happened.\n"
    "## Key events — bullet points, in order.\n"
    "## NPCs & monsters — who appeared, with a few words each.\n"
    "## Locations — places visited or named.\n"
    "## Open threads — unresolved hooks, quests, mysteries, promises, or cliffhangers.\n"
    "## Party state — notable HP/resources/conditions/loot IF mentioned.\n\n"
    "Be factual and brief; do not invent details that aren't in the transcript. Speaker labels "
    "may be player names or 'DM'."
)

MIN_UTTERANCES_FOR_RECAP = 4


def read_session(path: Path) -> list[Utterance]:
    utterances: list[Utterance] = []
    if not path.exists():
        return utterances
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            utterances.append(Utterance(speaker=rec["speaker"], text=rec["text"], ts=rec["ts"]))
        except (ValueError, KeyError):
            continue
    return utterances


def render_session(utterances: list[Utterance]) -> str:
    return "\n".join(f"{u.speaker}: {u.text}" for u in utterances)


async def generate_recap(brain, session_log: Path) -> str | None:
    """Summarize a session log into a recap. `brain` is any client with an async
    complete(system, user, max_tokens) (Claude for recaps). None if too short."""
    utterances = read_session(session_log)
    if len(utterances) < MIN_UTTERANCES_FOR_RECAP:
        return None
    return await brain.complete(RECAP_SYSTEM, render_session(utterances), max_tokens=900)


async def make_recap(brain, campaign: Campaign, session_log: Path) -> Path | None:
    """Generate and save a recap for a session log. Returns the recap path, or None."""
    text = await generate_recap(brain, session_log)
    if not text:
        return None
    path = campaign.recap_path_for(session_log)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def load_memory(campaign: Campaign, n: int = 1) -> str:
    """The most recent recap(s) as a 'Previously…' block for the system prompt, or ""."""
    recaps = campaign.latest_recaps(n)
    if not recaps:
        return ""
    body = "\n\n".join(p.read_text(encoding="utf-8").strip() for p in recaps)
    return "Previously in this campaign (recap of the most recent session(s)):\n\n" + body
