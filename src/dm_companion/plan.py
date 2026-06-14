"""Plan mode REPL — discuss and edit a campaign with the assistant, offline.

    python -m dm_companion.plan [campaign]

Talk through your rules/lore/NPCs; the assistant proposes adds/edits/deletes (you approve
each previewed change) and re-indexes when you exit. Needs only XAI_API_KEY. This is the
offline surface; the same editor powers on-command edits in Discord later.
"""

from __future__ import annotations

import asyncio
import itertools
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


class Spinner:
    """A single-line animated 'working…' indicator, updated with the current step label."""

    _FRAMES = "|/-\\"

    def __init__(self, stream=sys.stdout) -> None:
        self._stream = stream
        self._label = ""
        self._task: asyncio.Task | None = None

    def update(self, label: str) -> None:
        self._label = label

    def start(self, label: str = "working") -> None:
        self._label = label
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._spin())

    async def _spin(self) -> None:
        try:
            for frame in itertools.cycle(self._FRAMES):
                self._stream.write(f"\r{frame} {self._label}…".ljust(50))
                self._stream.flush()
                await asyncio.sleep(0.12)
        except asyncio.CancelledError:
            pass

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._stream.write("\r" + " " * 50 + "\r")  # clear the line
        self._stream.flush()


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

    spinner = Spinner()

    async def approve(preview_text: str) -> bool:
        await spinner.stop()  # pause the indicator so the diff/prompt is readable
        print("\n--- proposed change " + "-" * 40)
        print(preview_text)
        print("-" * 60)
        ans = await asyncio.to_thread(input, "Apply this change? [y/N] ")
        spinner.start("applying")
        return ans.strip().lower() in ("y", "yes")

    planner = Planner(claude, campaign, approve, store=store, on_status=spinner.update)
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
        spinner.start("thinking")
        try:
            reply = await planner.handle(user)
        finally:
            await spinner.stop()
        if reply:
            print(f"\nassistant> {reply}\n")

    await planner.finish()
    print(f"\n(plan session ended; index rebuilt if changed. usage: {claude.usage.summary()})")


if __name__ == "__main__":
    asyncio.run(main())
