"""Plan mode — a collaborative campaign-design conversation with approval-gated edits.

The DM and the assistant discuss the campaign; when a change is agreed, the assistant calls
the propose_edit tool, the DM approves the previewed diff, and it's written + re-indexed. The
assistant is a candid design partner: it flags rules that are unclear, contradictory, or
imbalanced rather than just complying.
"""

from __future__ import annotations

from typing import Awaitable, Callable

from loguru import logger

from . import editor
from .campaign import Campaign
from .claude import Claude
from .knowledge import ingest as knowledge_ingest

PLANNER_SYSTEM = (
    "You are a collaborative campaign designer and editor working WITH the Dungeon Master to "
    "build and refine their tabletop RPG campaign — its rules, lore, NPCs, locations, and house "
    "rules. Discuss ideas, answer questions, and when a concrete change is agreed, use the "
    "propose_edit tool to make it (every edit is shown to the DM and applied only if they "
    "approve).\n\n"
    "Be a candid design partner, not a yes-man. When a rule is unclear, contradicts existing "
    "material, is unbalanced, or simply doesn't make sense, SAY SO plainly, explain why, and offer "
    "a concrete fix — even if the DM didn't ask. Keep the campaign internally consistent.\n\n"
    "You have access to the whole campaign folder: use list_files to see what exists and read_file "
    "to open any document (PDFs and Word docs are text-extracted). Edits go to markdown/txt files "
    "anywhere in the campaign (subfolders fine) and require the DM's approval; to change a PDF or "
    "Word doc, write a markdown override/addendum. Be concise and concrete. Don't claim an edit is "
    "done until the tool result confirms it; if the DM declines, drop it unless they revisit it."
)

# approve(preview_text) -> True to apply, False to skip.
Approve = Callable[[str], Awaitable[bool]]
# on_status(label) -> None: a short progress label for a spinner/indicator (optional).
Status = Callable[[str], None]


def _file_listing(campaign: Campaign) -> str:
    files = campaign.list_files()
    return "\n".join(files) if files else "(no files yet — the folder is empty)"


class Planner:
    def __init__(self, claude: Claude, campaign: Campaign, approve: Approve,
                 store=None, retrieve_k: int = 5, on_status: Status | None = None) -> None:
        self._claude = claude
        self._campaign = campaign
        self._approve = approve
        self._store = store        # KnowledgeStore: reference docx/pdf (read-only) while editing
        self._retrieve_k = retrieve_k
        self._status = on_status or (lambda _label: None)
        self._dirty = False
        self._system = (
            PLANNER_SYSTEM
            + "\n\nFILES IN THIS CAMPAIGN (open any with read_file):\n"
            + _file_listing(campaign)
        )
        self._messages: list = []  # Anthropic messages; system is passed separately

    def _reference(self, query: str) -> str:
        if self._store is None:
            return ""
        try:
            chunks = self._store.retrieve(query, self._retrieve_k)
        except Exception as e:
            logger.warning(f"planner retrieve failed: {e}")
            return ""
        return "\n\n".join(f"[{c.source}] {c.text}" for c in chunks)

    async def handle(self, user_text: str, *, max_iters: int = 6) -> str:
        ref = self._reference(user_text)
        content = (
            f"Relevant excerpts from the campaign's books/notes (read-only references — "
            f"PDFs/Word docs you can cite but not edit):\n{ref}\n\n---\n\n{user_text}"
            if ref
            else user_text
        )
        self._messages.append({"role": "user", "content": content})
        for _ in range(max_iters):
            self._status("thinking")
            msg = await self._claude.create(
                self._system,
                self._messages,
                tools=[editor.LIST_FILES_TOOL, editor.READ_FILE_TOOL, editor.EDIT_TOOL_ANTHROPIC],
                max_tokens=16000,  # room for full documents written into propose_edit.content
            )
            self._messages.append({"role": "assistant", "content": msg.content})
            if msg.stop_reason == "max_tokens":
                logger.warning("planner turn hit max_tokens — a long edit may be truncated")
            tool_uses = [b for b in msg.content if b.type == "tool_use"]
            text = "".join(b.text for b in msg.content if b.type == "text").strip()
            if not tool_uses:
                return text
            results = [
                {"type": "tool_result", "tool_use_id": tu.id, "content": await self._run_tool(tu)}
                for tu in tool_uses
            ]
            self._messages.append({"role": "user", "content": results})
        return "(stopped after several tool steps — let's continue.)"

    async def _run_tool(self, tu) -> str:
        args = tu.input if isinstance(tu.input, dict) else {}

        # Read-only tools: auto-execute, no approval.
        if tu.name == "list_files":
            self._status("listing files")
            files = self._campaign.list_files()
            return "\n".join(files) if files else "(no files in the campaign folder)"
        if tu.name == "read_file":
            self._status(f"reading {args.get('path', '')}")
            try:
                return editor.read_file(self._campaign, args.get("path", ""))
            except Exception as e:
                return f"could not read: {e}"
        if tu.name != "propose_edit":
            return f"unknown tool {tu.name}"

        self._status(f"preparing edit to {args.get('filename', '')}")

        # Write tool: approval-gated.
        edit = editor.Edit(
            action=args.get("action", ""),
            filename=args.get("filename", ""),
            content=args.get("content", ""),
            find=args.get("find", ""),
            reason=args.get("reason", ""),
        )
        # An empty content on create/append, or a full rewrite (replace with no `find`), is the
        # truncation bug — don't write an empty file; tell the model to resend. (replace WITH a
        # `find` and empty content is a legitimate "delete this snippet".)
        rewrite = edit.action == "replace" and not edit.find.strip()
        if edit.action in ("create", "append") or rewrite:
            if not edit.content.strip():
                return (
                    "ERROR: no content was received for this edit (it may have been cut off "
                    "mid-message). Nothing was written. Re-send propose_edit with the full "
                    "'content' included — keep it focused if the document is very long."
                )
        try:
            prev = editor.preview(self._campaign, edit)
        except Exception as e:
            return f"could not prepare edit: {e}"
        if not await self._approve(prev):
            return "The DM declined this change."
        try:
            path = editor.apply(self._campaign, edit)
        except Exception as e:
            return f"apply failed: {e}"
        self._dirty = True
        return f"Applied to {path.name}."

    async def finish(self) -> None:
        """Rebuild the knowledge index if anything changed, so play mode sees the edits."""
        if self._dirty:
            try:
                knowledge_ingest.ingest(self._campaign)
            except Exception as e:
                logger.warning(f"re-index after edits failed: {e}")
            self._dirty = False
