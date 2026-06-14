"""Generate a session recap from the latest session log — offline, no Discord.

    python -m dm_companion.recap [campaign]

Reads the most recent campaigns/<campaign>/sessions/*.jsonl, summarizes it with Grok,
prints the recap, and saves it to campaigns/<campaign>/recaps/. Needs only XAI_API_KEY.
"""

from __future__ import annotations

import asyncio
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from . import sessions
from .campaign import Campaign
from .claude import Claude
from .config import REPO_ROOT  # importing this loads .env


async def main() -> None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit(f"ANTHROPIC_API_KEY is not set in {REPO_ROOT / '.env'}.")
    name = sys.argv[1] if len(sys.argv) > 1 else os.getenv("CAMPAIGN", "default")

    campaign = Campaign(REPO_ROOT / "campaigns", name)
    campaign.ensure_dirs()
    log = campaign.latest_session_log()
    if log is None:
        raise SystemExit(f"No session logs found in {campaign.sessions}.")

    claude = Claude(api_key, os.getenv("RECAP_MODEL", "claude-haiku-4-5"))
    print(f"=== recap for '{name}' from {log.name} ===\n")
    path = await sessions.make_recap(claude, campaign, log)
    if path is None:
        print("Session too short to recap.")
        return
    print(path.read_text(encoding="utf-8"))
    print(f"saved -> {path}  |  usage: {claude.usage.summary()}")


if __name__ == "__main__":
    asyncio.run(main())
