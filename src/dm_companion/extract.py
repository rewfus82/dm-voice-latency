"""Text extraction for campaign files — shared by ingest and the file tools."""

from __future__ import annotations

from pathlib import Path

TEXT_EXT = {".md", ".markdown", ".txt"}
PDF_EXT = {".pdf"}
DOCX_EXT = {".docx"}
READABLE_EXT = TEXT_EXT | PDF_EXT | DOCX_EXT


def extract_text(path: Path) -> str:
    """Return the text of a campaign file, or "" for binary/unsupported types."""
    ext = path.suffix.lower()
    if ext in TEXT_EXT:
        return path.read_text(encoding="utf-8", errors="ignore")
    if ext in PDF_EXT:
        import fitz  # pymupdf

        with fitz.open(path) as doc:
            return "\n\n".join(page.get_text() for page in doc)
    if ext in DOCX_EXT:
        import docx  # python-docx

        d = docx.Document(path)
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for table in d.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n\n".join(parts)
    return ""
