"""Configuration — loads .env and resolves channels + the active campaign."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# src/dm_companion/config.py -> repo root is two parents up from the package dir.
REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"{name} is not set. Add it to {REPO_ROOT / '.env'} (see .env.example).")
    return value


def _require_int(name: str) -> int:
    raw = _require(name)
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a numeric Discord ID, got {raw!r}.")


@dataclass(frozen=True)
class Config:
    discord_bot_token: str
    voice_channel_id: int       # the table's voice channel the bot listens in
    dm_assist_channel_id: int   # private text channel only the DM reads
    guild_id: int | None
    xai_api_key: str
    anthropic_api_key: str
    deepgram_api_key: str
    grok_text_model: str   # Grok: fast at-the-table loop
    plan_model: str        # Claude: plan mode (design/critique)
    recap_model: str       # Claude: session recaps
    campaign: str
    campaigns_root: Path


def load_config() -> Config:
    guild = os.getenv("DISCORD_GUILD_ID")
    return Config(
        discord_bot_token=_require("DISCORD_BOT_TOKEN"),
        voice_channel_id=_require_int("DISCORD_VOICE_CHANNEL_ID"),
        dm_assist_channel_id=_require_int("DM_ASSIST_CHANNEL_ID"),
        guild_id=int(guild) if guild else None,
        xai_api_key=_require("XAI_API_KEY"),
        anthropic_api_key=_require("ANTHROPIC_API_KEY"),
        deepgram_api_key=_require("DEEPGRAM_API_KEY"),
        grok_text_model=os.getenv("GROK_TEXT_MODEL", "grok-4-1-fast"),
        plan_model=os.getenv("PLAN_MODEL", "claude-sonnet-4-6"),
        recap_model=os.getenv("RECAP_MODEL", "claude-haiku-4-5"),
        campaign=os.getenv("CAMPAIGN", "default"),
        campaigns_root=REPO_ROOT / "campaigns",
    )
