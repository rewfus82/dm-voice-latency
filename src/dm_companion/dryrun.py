"""Offline dry run — see the brain + proactive engine work WITHOUT Discord.

Pipes a scripted table conversation through the real ProactiveEngine and real Grok,
and prints what the bot would post to #dm-assist. Tests the two things that actually
matter: does it surface useful help on rules/lore moments, and does it stay SILENT on
off-topic chatter? Needs only XAI_API_KEY (no Discord bot, no Deepgram).

    python -m dm_companion.dryrun

It also writes a real session log to campaigns/dryrun/sessions/ so Phase 2 (recaps)
has something to chew on.
"""

from __future__ import annotations

import asyncio
import os
import sys

# The Windows console defaults to cp1252; force UTF-8 so em dashes / labels render.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from . import sessions
from .brain import Grok
from .campaign import Campaign
from .config import REPO_ROOT  # importing this loads .env
from .knowledge.store import KnowledgeStore
from .playbook import build_system_prompt
from .proactive import ProactiveEngine
from .transcript import RollingTranscript, SessionLog, Utterance

# (speaker, text, seconds to wait after this line). A goblin fight with rules
# questions and DM narration — plus deliberate off-topic chatter to test silence.
SCRIPT: list[tuple[str, str, float]] = [
    ("DM", "You shoulder open the mossy door and the air turns cold. Three goblins look up from a cookfire, and a fourth in bone charms hangs back.", 1.2),
    ("Alex (Rogue)", "I'm still hidden from the hallway, right? I want to sneak attack the closest one.", 1.4),
    ("DM", "You're hidden, yes. Everyone roll initiative.", 1.6),
    ("Jordan (Cleric)", "What's a goblin's AC again? I rolled a 14 to hit.", 1.8),
    ("Sam (Wizard)", "Hey if that shaman tries to cast something, can I Counterspell it?", 2.0),
    ("Sam (Wizard)", "Oh also did everyone catch that meme Kyle posted in the group chat earlier? lol", 2.0),
    ("Alex (Rogue)", "Anyway — sneak attack, I have advantage since I'm hidden, so that's an extra 2d6 yeah?", 2.0),
    ("DM", "The shaman raises a bone wand and starts a guttural chant; a sickly green light gathers at its tip.", 2.2),
    ("Jordan (Cleric)", "Ugh I need to refill my coffee, one sec.", 1.6),
    ("DM", "Take your time. Sam, you're up — the chant is only half finished.", 2.4),
]


async def main() -> None:
    api_key = os.getenv("XAI_API_KEY")
    if not api_key:
        raise SystemExit(f"XAI_API_KEY is not set in {REPO_ROOT / '.env'}.")
    model = os.getenv("GROK_TEXT_MODEL", "grok-4-1-fast")

    campaign = Campaign(REPO_ROOT / "campaigns", "dryrun")
    campaign.ensure_dirs()
    session_log = SessionLog(campaign.new_session_log_path())

    grok = Grok(api_key, model)
    transcript = RollingTranscript()

    async def post(text: str) -> None:
        print(f"\n  >>> [#dm-assist]  {text}\n")

    # Cross-session memory (Phase 2): if a prior recap exists, carry it into context.
    memory = sessions.load_memory(campaign, n=1)

    # Knowledge pack (Phase 3): ground in campaigns/dryrun/assets/ if ingested.
    store = KnowledgeStore(campaign.index)
    store = store if (store.load() and len(store) > 0) else None

    # Tighter timings than production so the whole scene plays in ~30s.
    engine = ProactiveEngine(
        grok, build_system_prompt(memory), transcript, post,
        debounce_secs=1.0, min_interval_secs=3.0, store=store,
    )
    engine.start()

    print(f"=== dry run — brain={model} (no Discord) | "
          f"memory: {'prior recap' if memory else 'none'} | "
          f"knowledge: {len(store) if store else 0} chunks ===\n")
    for speaker, text, gap in SCRIPT:
        utt = Utterance.now(speaker, text)
        transcript.add(utt)
        session_log.append(utt)
        print(f"  {speaker}: {text}")
        engine.notify()
        await asyncio.sleep(gap)

    await asyncio.sleep(2.5)  # let the final evaluation land
    await engine.stop()
    print(f"\n=== done. Grok usage: {grok.usage.summary()} ===")
    print(f"session log: {session_log.path}")


if __name__ == "__main__":
    asyncio.run(main())
