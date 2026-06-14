"""Approval-gated edits to a campaign's writable docs (markdown/txt in assets/).

The assistant can only *propose* edits via the `propose_edit` tool; nothing is written
until the DM approves the previewed diff. PDFs are read-only sources — writes go to
markdown/txt (a proposed override/addendum, which grounding already prefers and cites).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from .campaign import Campaign

ALLOWED_EXT = {".md", ".txt"}

# Tool the model calls to propose a change (see planner.py for the approval loop).
EDIT_TOOL = {
    "type": "function",
    "function": {
        "name": "propose_edit",
        "description": (
            "Propose a change to a campaign document (markdown/txt in the assets folder) — "
            "adding, altering, or deleting rules, lore, NPCs, locations, etc. The change is "
            "shown to the DM and only applied if they approve. Do not claim a change is done "
            "until the tool result confirms it was applied."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "append", "replace", "delete"]},
                "filename": {
                    "type": "string",
                    "description": "Target file in assets/, e.g. 'house_rules.md'. md/txt only.",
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


def _safe_path(campaign: Campaign, filename: str) -> Path:
    name = Path(filename).name  # strip any directory components (no traversal)
    if not name:
        raise ValueError("empty filename")
    path = campaign.assets / name
    if path.suffix.lower() not in ALLOWED_EXT:
        path = path.with_suffix(".md")  # force a writable text format
    return path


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
