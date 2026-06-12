"""Rolling transcript buffer (for the prompt) + append-only session log (for memory).

The rolling buffer is what the proactive engine sends to Grok. The session log is the
durable, diarized record on disk that Phase 2 turns into recaps and cross-session memory.
"""

from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Utterance:
    speaker: str
    text: str
    ts: float

    @classmethod
    def now(cls, speaker: str, text: str) -> "Utterance":
        return cls(speaker=speaker, text=text, ts=time.time())


class RollingTranscript:
    """Recent speaker-labeled lines, trimmed to a character budget (cheap, recent context)."""

    def __init__(self, max_chars: int = 4000) -> None:
        self._items: deque[Utterance] = deque()
        self._max_chars = max_chars

    def add(self, utt: Utterance) -> None:
        self._items.append(utt)
        while len(self._items) > 1 and self._rendered_len() > self._max_chars:
            self._items.popleft()

    def _rendered_len(self) -> int:
        return sum(len(i.speaker) + len(i.text) + 2 for i in self._items)

    def render(self) -> str:
        return "\n".join(f"{i.speaker}: {i.text}" for i in self._items)

    def __len__(self) -> int:
        return len(self._items)


class SessionLog:
    """Append-only JSONL of every finalized utterance — Phase 2 builds recaps from this."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, utt: Utterance) -> None:
        record = {"ts": utt.ts, "speaker": utt.speaker, "text": utt.text}
        with self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    @property
    def path(self) -> Path:
        return self._path
