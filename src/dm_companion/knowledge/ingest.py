"""Ingest a campaign's assets/ folder into its knowledge index.

    python -m dm_companion.knowledge.ingest [campaign]

Re-runnable; rebuilds the index from scratch. Phase 3 v1 handles text/markdown and PDF
(the bulk of rulebooks and notes). Image captioning and audio transcription are a later
sub-phase — those files are skipped for now with a note.
"""

from __future__ import annotations

import sys

from ..campaign import Campaign
from ..config import REPO_ROOT
from .store import Chunk, KnowledgeStore

TEXT_EXT = {".md", ".markdown", ".txt"}
PDF_EXT = {".pdf"}
DOCX_EXT = {".docx"}
LATER_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp3", ".wav", ".m4a", ".ogg"}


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


def _read_pdf(path) -> str:
    import fitz  # pymupdf

    with fitz.open(path) as doc:
        return "\n\n".join(page.get_text() for page in doc)


def _read_docx(path) -> str:
    import docx  # python-docx

    doc = docx.Document(path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:  # capture table content too (stat blocks, templates)
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)


def ingest(campaign: Campaign) -> int:
    chunks: list[Chunk] = []
    for f in sorted(campaign.assets.rglob("*")):
        if not f.is_file() or f.name.startswith("~$"):
            continue  # skip dirs and Word/Office lock files (~$...)
        rel = str(f.relative_to(campaign.assets))
        ext = f.suffix.lower()
        try:
            if ext in TEXT_EXT:
                chunks += _chunk_text(f.read_text(encoding="utf-8", errors="ignore"), rel)
            elif ext in PDF_EXT:
                chunks += _chunk_text(_read_pdf(f), rel)
            elif ext in DOCX_EXT:
                chunks += _chunk_text(_read_docx(f), rel)
            elif ext in LATER_EXT:
                print(f"  skip {rel} ({ext}) — image/audio ingestion is a later sub-phase")
            else:
                print(f"  skip {rel} ({ext}) — unsupported type")
        except Exception as e:
            print(f"  error on {rel}: {e}")
    KnowledgeStore(campaign.index).build(chunks)
    return len(chunks)


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "default"
    campaign = Campaign(REPO_ROOT / "campaigns", name)
    campaign.ensure_dirs()
    print(f"Ingesting campaigns/{name}/assets/ ...")
    n = ingest(campaign)
    print(f"Indexed {n} chunks -> {campaign.index}")


if __name__ == "__main__":
    main()
