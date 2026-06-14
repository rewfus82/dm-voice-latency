"""Plan mode REPL — discuss and edit a campaign with the assistant, offline.

    python -m dm_companion.plan [campaign]

Talk through your rules/lore/NPCs; the assistant proposes adds/edits/deletes (you approve
each previewed change) and re-indexes when you exit. Needs only XAI_API_KEY. This is the
offline surface; the same editor powers on-command edits in Discord later.
"""

from __future__ import annotations

import asyncio
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from .campaign import Campaign
from .claude import Claude
from .config import REPO_ROOT  # importing this loads .env
from .knowledge.store import KnowledgeStore
from .planner import Planner


async def main() -> None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit(f"ANTHROPIC_API_KEY is not set in {REPO_ROOT / '.env'}.")
    name = sys.argv[1] if len(sys.argv) > 1 else os.getenv("CAMPAIGN", "default")
    model = os.getenv("PLAN_MODEL", "claude-sonnet-4-6")

    campaign = Campaign(REPO_ROOT / "campaigns", name)
    campaign.ensure_dirs()
    claude = Claude(api_key, model)

    store = KnowledgeStore(campaign.index)
    store = store if (store.load() and len(store) > 0) else None

    async def approve(preview_text: str) -> bool:
        print("\n--- proposed change " + "-" * 40)
        print(preview_text)
        print("-" * 60)
        ans = await asyncio.to_thread(input, "Apply this change? [y/N] ")
        return ans.strip().lower() in ("y", "yes")

    planner = Planner(claude, campaign, approve, store=store)
    kb = f"{len(store)} chunks" if store else "none (run knowledge.ingest)"
    print(f"=== plan mode — campaign '{name}' ({model}) | knowledge: {kb}. 'exit' to quit. ===")
    print("Discuss the campaign; I'll propose adds/edits/deletes for your approval,")
    print("and tell you when something seems off, unbalanced, or contradictory.\n")

    while True:
        try:
            user = await asyncio.to_thread(input, "you> ")
        except (EOFError, KeyboardInterrupt):
            break
        if user.strip().lower() in ("exit", "quit", ":q"):
            break
        if not user.strip():
            continue
        reply = await planner.handle(user)
        if reply:
            print(f"\nassistant> {reply}\n")

    await planner.finish()
    print(f"\n(plan session ended; index rebuilt if changed. usage: {claude.usage.summary()})")


if __name__ == "__main__":
    asyncio.run(main())
