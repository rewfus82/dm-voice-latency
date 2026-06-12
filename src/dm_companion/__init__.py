"""Discord Dungeon Master companion.

A Discord bot that joins the table's voice channel, transcribes every player
(diarization is free — each speaker is a separate Discord audio stream), and
proactively feeds the DM private text help grounded in the campaign.

Phase 1 (this build): the core listening loop — voice receive -> per-speaker STT
-> rolling transcript (+ persisted session log) -> proactive Grok one-liners to a
private channel. Later phases add recaps/memory, a pluggable knowledge pack,
game-state tracking, slash commands, and media generation.

Run with:  python -m dm_companion
"""
