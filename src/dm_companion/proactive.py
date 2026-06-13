"""Proactive engine — decides when to ask Grok and whether to post the result.

Cost + noise control, in layers:
  - **debounce**: only evaluate once the table goes quiet for a few seconds (so we
    don't fire mid-sentence and we batch a turn's worth of context per call);
  - **min interval**: never evaluate more than once per ~N seconds (caps Grok calls);
  - **silent by default**: the model returns "" when nothing's useful — no post;
  - **de-dupe**: skip a suggestion that's near-identical to the last one posted.
"""

from __future__ import annotations

import asyncio
import difflib
import time
from collections import deque
from typing import Awaitable, Callable

from loguru import logger

from .brain import Grok
from .transcript import RollingTranscript

# Models often "speak" their silence instead of returning empty — treat these as silence.
_SILENT_MARKERS = frozenset({
    "", "no text", "no text at all", "empty", "nothing", "none", "n/a", "na",
    "no comment", "no note", "no notes", "no suggestion", "no suggestions",
    "silence", "pass", "skip", "no help needed", "nothing to add", "no input",
})


class ProactiveEngine:
    def __init__(
        self,
        grok: Grok,
        system_prompt: str,
        transcript: RollingTranscript,
        post: Callable[[str], Awaitable[None]],
        *,
        debounce_secs: float = 4.0,
        min_interval_secs: float = 15.0,
        dedupe_ratio: float = 0.82,
        store=None,            # optional KnowledgeStore for grounding (Phase 3)
        retrieve_k: int = 4,
    ) -> None:
        self._grok = grok
        self._system = system_prompt
        self._transcript = transcript
        self._post = post
        self._debounce = debounce_secs
        self._min_interval = min_interval_secs
        self._dedupe = dedupe_ratio
        self._store = store
        self._retrieve_k = retrieve_k

        self._wake = asyncio.Event()
        self._last_eval = 0.0
        self._last_line = ""
        self._recent: deque[str] = deque(maxlen=4)  # notes already given (anti-repeat)
        self._running = False
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        self._running = False
        self._wake.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=2)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()

    def notify(self) -> None:
        """Called when a new finalized utterance lands."""
        self._wake.set()

    async def _worker(self) -> None:
        while self._running:
            await self._wake.wait()
            self._wake.clear()
            if not self._running:
                break
            await asyncio.sleep(self._debounce)
            if self._wake.is_set():
                continue  # more talk arrived during the debounce window — re-settle
            await self._evaluate()

    async def _evaluate(self) -> None:
        now = time.monotonic()
        if now - self._last_eval < self._min_interval or len(self._transcript) == 0:
            return
        self._last_eval = now
        try:
            line = await self._grok.suggest(self._system, self._build_user_content())
        except Exception as e:
            logger.warning(f"proactive: Grok call failed: {e}")
            return
        if self._looks_silent(line) or self._is_duplicate(line):
            return
        self._last_line = line
        self._recent.append(line)
        try:
            await self._post(line)
            logger.debug(f"proactive: posted | grok usage [{self._grok.usage.summary()}]")
        except Exception as e:
            logger.warning(f"proactive: post failed: {e}")

    def _build_user_content(self) -> str:
        # Keep the system prompt (the cached prefix) stable; put volatile context in
        # the user turn: grounded material + notes already given + the transcript.
        parts = []
        grounded = self._retrieve_grounding()
        if grounded:
            parts.append(
                "Relevant material from THIS campaign's books/notes (prefer this over general "
                "knowledge; cite the source in [brackets] when you use it):\n" + grounded
            )
        if self._recent:
            already = "\n".join(f"- {r}" for r in self._recent)
            parts.append(
                "Notes you have ALREADY given recently — do NOT repeat or rephrase these:\n"
                f"{already}"
            )
        parts.append("Conversation so far (most recent last):\n" + self._transcript.render())
        return "\n\n".join(parts)

    def _retrieve_grounding(self) -> str:
        if self._store is None:
            return ""
        try:
            query = self._transcript.render()[-1500:]
            chunks = self._store.retrieve(query, self._retrieve_k)
        except Exception as e:
            logger.warning(f"knowledge retrieve failed: {e}")
            return ""
        return "\n\n".join(f"[{c.source}] {c.text}" for c in chunks)

    def _looks_silent(self, line: str) -> bool:
        return line.strip().lower().strip("().!*\"' ") in _SILENT_MARKERS

    def _is_duplicate(self, line: str) -> bool:
        if not self._last_line:
            return False
        ratio = difflib.SequenceMatcher(None, line.lower(), self._last_line.lower()).ratio()
        return ratio > self._dedupe
