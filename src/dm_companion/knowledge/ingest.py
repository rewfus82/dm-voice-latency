"""Ingest a campaign's files into its knowledge index.

    python -m dm_companion.knowledge.ingest [campaign]

Walks the whole campaign folder (subfolders included), extracts text from md/txt/pdf/docx,
chunks and embeds it. Skips the hidden .dm_companion/ bookkeeping, dotfiles, and ~$ temp files.
Re-runnable; rebuilds the index. (Image/audio ingestion is a later sub-phase.)
"""

from __future__ import annotations

import sys

from ..campaign import Campaign
from ..config import REPO_ROOT
from ..extract import READABLE_EXT, extract_text
from .store import Chunk, KnowledgeStore


def _chunk_text(text: str, source: str, *, max_chars: int = 1000) -> list[Chunk]:
    """Pack paragraphs into ~max_chars chunks; hard-split any oversized paragraph."""
    chunks: list[Chunk] = []
    buf = ""
    for para in (p.strip() for p in text.split("\n\n")):
        if not para:
            continue
        if len(para) > max_chars:
            if buf:
                chunks.append(Chunk(buf, source))
                buf = ""
            for i in range(0, len(para), max_chars):
                chunks.append(Chunk(para[i : i + max_chars], source))
            continue
        if buf and len(buf) + len(para) + 2 > max_chars:
            chunks.append(Chunk(buf, source))
            buf = para
        else:
            buf = f"{buf}\n\n{para}" if buf else para
    if buf:
        chunks.append(Chunk(buf, source))
    return chunks


def ingest(campaign: Campaign) -> int:
    chunks: list[Chunk] = []
    for rel in campaign.list_files():
        path = campaign.dir / rel
        ext = path.suffix.lower()
        if ext not in READABLE_EXT:
            print(f"  skip {rel} ({ext or 'no ext'}) — not text-extractable yet")
            continue
        try:
            text = extract_text(path)
            if text.strip():
                chunks += _chunk_text(text, rel)
        except Exception as e:
            print(f"  error on {rel}: {e}")
    KnowledgeStore(campaign.index).build(chunks)
    return len(chunks)


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "default"
    campaign = Campaign(REPO_ROOT / "campaigns", name)
    campaign.ensure_dirs()
    print(f"Ingesting campaigns/{name}/ ...")
    n = ingest(campaign)
    print(f"Indexed {n} chunks -> {campaign.index}")


if __name__ == "__main__":
    main()
