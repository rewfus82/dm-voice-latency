"""Approval-gated edits to a campaign's writable docs (markdown/txt in assets/).

The assistant can only *propose* edits via the `propose_edit` tool; nothing is written
until the DM approves the previewed diff. PDFs are read-only sources — writes go to
markdown/txt (a proposed override/addendum, which grounding already prefers and cites).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .campaign import Campaign
from .extract import READABLE_EXT, extract_text

ALLOWED_EXT = {".md", ".txt"}  # writable formats; reads can be any text-extractable type

# Read-only tools (auto-executed, no approval needed).
LIST_FILES_TOOL = {
    "name": "list_files",
    "description": "List the campaign's files (relative paths, subfolders included). "
    "Use this to see what material exists before reading or editing.",
    "input_schema": {"type": "object", "properties": {}},
}
READ_FILE_TOOL = {
    "name": "read_file",
    "description": "Read a campaign file's text (markdown/txt/pdf/docx are extracted). "
    "Use this to open a specific document before discussing or editing it.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path within the campaign folder, e.g. "
                "\"Player's Handbook.docx\" or \"rules/combat.md\".",
            }
        },
        "required": ["path"],
    },
}

# Tool the model calls to propose a change (see planner.py for the approval loop).
EDIT_TOOL = {
    "type": "function",
    "function": {
        "name": "propose_edit",
        "description": (
            "Propose a change to a campaign document — adding, altering, or deleting rules, "
            "lore, NPCs, locations, etc. Writes go to markdown/txt files anywhere in the "
            "campaign folder (subfolders allowed); to change a PDF or Word doc, write a "
            "markdown override/addendum instead. The change is shown to the DM and applied "
            "only if they approve. Do not claim a change is done until the tool result confirms it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "append", "replace", "delete"]},
                "filename": {
                    "type": "string",
                    "description": "Relative path within the campaign folder (subfolders ok), "
                    "e.g. 'house_rules.md' or 'rules/ammo.md'. Writable as md/txt.",
                },
                "content": {
                    "type": "string",
                    "description": "New text (create/append) or replacement text (replace).",
                },
                "find": {
                    "type": "string",
                    "description": "replace only: the exact existing text to swap out. Omit to rewrite the whole file.",
                },
                "reason": {"type": "string", "description": "Why this change."},
            },
            "required": ["action", "filename", "reason"],
        },
    },
}


# Same tool in Anthropic's schema shape (name/description/input_schema) for Claude.
EDIT_TOOL_ANTHROPIC = {
    "name": EDIT_TOOL["function"]["name"],
    "description": EDIT_TOOL["function"]["description"],
    "input_schema": EDIT_TOOL["function"]["parameters"],
}


@dataclass
class Edit:
    action: str
    filename: str
    content: str = ""
    find: str = ""
    reason: str = ""


def _safe_path(campaign: Campaign, filename: str):
    if not filename.strip():
        raise ValueError("empty filename")
    path = campaign.resolve(filename)  # confined to the campaign folder, not .dm_companion
    if path.suffix.lower() not in ALLOWED_EXT:
        path = path.with_suffix(".md")  # writes go to a text format
    return path


def read_file(campaign: Campaign, relpath: str, *, max_chars: int = 8000) -> str:
    """Read a campaign file's text (md/txt/pdf/docx), truncated for the model."""
    path = campaign.resolve(relpath)
    if not path.exists():
        return f"(no such file: {relpath})"
    if path.suffix.lower() not in READABLE_EXT:
        return f"({relpath} is not text-readable — {path.suffix or 'no extension'})"
    text = extract_text(path).strip()
    if not text:
        return "(empty or no extractable text)"
    return text if len(text) <= max_chars else text[:max_chars] + "\n…(truncated)"


def _diff(old: str, new: str) -> str:
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2))
    return "\n".join(lines[2:]) if len(lines) > 2 else "(no textual change)"


def _resulting_text(campaign: Campaign, edit: Edit) -> tuple[str, str, str]:
    """Return (header, old_text, new_text) for a non-delete edit."""
    path = _safe_path(campaign, edit.filename)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    if edit.action == "create":
        return (("OVERWRITE" if old else "CREATE") + f" {path.name}", old, edit.content)
    if edit.action == "append":
        return (f"APPEND to {path.name}", old, old + ("\n\n" if old else "") + edit.content)
    if edit.action == "replace":
        if edit.find and edit.find in old:
            return (f"REPLACE in {path.name}", old, old.replace(edit.find, edit.content))
        return (f"REWRITE {path.name}", old, edit.content)
    raise ValueError(f"unknown action {edit.action!r}")


def preview(campaign: Campaign, edit: Edit) -> str:
    path = _safe_path(campaign, edit.filename)
    if edit.action == "delete":
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        return f"DELETE {path.name}\n(reason: {edit.reason})\n" + _diff(old, "")
    header, old, new = _resulting_text(campaign, edit)
    return f"{header}\n(reason: {edit.reason})\n" + _diff(old, new)


def apply(campaign: Campaign, edit: Edit) -> Path:
    path = _safe_path(campaign, edit.filename)
    if edit.action == "delete":
        if path.exists():
            path.unlink()
        return path
    _, _, new = _resulting_text(campaign, edit)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new if new.endswith("\n") else new + "\n", encoding="utf-8")
    return path
