"""Pluggable knowledge pack (Phase 3).

The DM drops a folder of assets (rulebooks, lore, notes) into campaigns/<name>/assets/;
`ingest` turns them into a local vector index, and the proactive engine retrieves the most
relevant chunks each turn to ground its suggestions. Ruleset-agnostic — swap the folder, no code.
"""
