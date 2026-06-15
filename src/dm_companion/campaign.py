"""Campaign on disk.

`campaigns/<name>/` **is** the DM's campaign folder — drop your files/subfolders in
directly (rulebooks, lore, NPCs, art…). The bot keeps its own bookkeeping in a hidden
`.dm_companion/` inside it, out of your way:

    campaigns/<name>/
      <your files, any structure>      # the model can read all of this, write text here
      .dm_companion/
        index/      # vector index built from your files
        sessions/   # <ISO>.jsonl diarized transcript per session
        recaps/     # <ISO>.md per-session recap
        state.json  # live game state
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

META_DIR = ".dm_companion"

# Files the assistant never sees: redundant .docx originals (we keep the .txt/.md), and any
# directory named "OLD" (archived/superseded material). Matched case-insensitively.
IGNORE_EXT = {".docx"}
IGNORE_DIR_NAMES = {"old"}


class Campaign:
    def __init__(self, root: Path, name: str) -> None:
        self.name = name
        self.dir = root / name          # content root — the DM's campaign folder
        self.meta = self.dir / META_DIR  # bot bookkeeping (hidden, off-limits to the model)
        self.index = self.meta / "index"
        self.sessions = self.meta / "sessions"
        self.recaps = self.meta / "recaps"
        self.state_path = self.meta / "state.json"

    def ensure_dirs(self) -> None:
        for d in (self.dir, self.index, self.sessions, self.recaps):
            d.mkdir(parents=True, exist_ok=True)

    # --- bookkeeping paths -------------------------------------------------
    def new_session_log_path(self) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
        return self.sessions / f"{stamp}.jsonl"

    def latest_session_log(self) -> Path | None:
        logs = sorted(self.sessions.glob("*.jsonl"))
        return logs[-1] if logs else None

    def recap_path_for(self, session_log: Path) -> Path:
        return self.recaps / f"{session_log.stem}.md"

    def latest_recaps(self, n: int = 1) -> list[Path]:
        recaps = sorted(self.recaps.glob("*.md"))
        return recaps[-n:] if recaps else []

    # --- content access (what the model can see / touch) -------------------
    def _is_meta(self, path: Path) -> bool:
        meta = self.meta.resolve()
        rp = path.resolve()
        return rp == meta or meta in rp.parents

    def list_files(self) -> list[str]:
        """Relative paths of the DM's campaign files.

        Excludes: .dm_companion bookkeeping, dotfiles, ~$ temp files, .docx originals
        (IGNORE_EXT), and any OLD/ archive directory (IGNORE_DIR_NAMES).
        """
        out: list[str] = []
        for f in sorted(self.dir.rglob("*")):
            if not f.is_file() or f.name.startswith("~$") or self._is_meta(f):
                continue
            if f.suffix.lower() in IGNORE_EXT:
                continue
            rel = f.relative_to(self.dir)
            parts_lower = [p.lower() for p in rel.parts]
            if any(p.startswith(".") for p in rel.parts):
                continue
            if any(p in IGNORE_DIR_NAMES for p in parts_lower[:-1]):  # dir parts only
                continue
            out.append(str(rel))
        return out

    def resolve(self, relpath: str) -> Path:
        """Resolve a relative path inside the campaign folder; reject escapes and .dm_companion."""
        root = self.dir.resolve()
        p = (root / relpath).resolve()
        try:
            p.relative_to(root)
        except ValueError:
            raise ValueError("path escapes the campaign folder")
        if self._is_meta(p):
            raise ValueError("the .dm_companion folder is off-limits")
        return p
