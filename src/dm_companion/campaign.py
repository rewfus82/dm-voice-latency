"""Campaign directory layout — the on-disk seam every later phase plugs into.

    campaigns/<name>/
      assets/    # the DM's drop-folder (PDF/img/audio/text)   [Phase 3]
      index/     # vector store built from assets               [Phase 3]
      sessions/  # <ISO>.jsonl diarized transcript per session  [Phase 1/2]
      recaps/    # <ISO>.md per-session recap                   [Phase 2]
      state.json # live game state                              [Phase 4]
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path


class Campaign:
    def __init__(self, root: Path, name: str) -> None:
        self.name = name
        self.dir = root / name
        self.assets = self.dir / "assets"
        self.index = self.dir / "index"
        self.sessions = self.dir / "sessions"
        self.recaps = self.dir / "recaps"
        self.state_path = self.dir / "state.json"

    def ensure_dirs(self) -> None:
        for d in (self.assets, self.index, self.sessions, self.recaps):
            d.mkdir(parents=True, exist_ok=True)

    def new_session_log_path(self) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
        return self.sessions / f"{stamp}.jsonl"
