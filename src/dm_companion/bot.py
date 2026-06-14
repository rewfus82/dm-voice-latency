"""The Discord bot: join the voice channel, transcribe every speaker, feed the DM."""

from __future__ import annotations

import asyncio

import discord
from discord.ext import voice_recv
from loguru import logger

from . import sessions
from .brain import Grok
from .campaign import Campaign
from .claude import Claude
from .config import Config, load_config
from .knowledge.store import KnowledgeStore
from .playbook import build_system_prompt
from .proactive import ProactiveEngine
from .stt import STTManager
from .transcript import RollingTranscript, SessionLog, Utterance


class CompanionBot(discord.Client):
    def __init__(self, cfg: Config) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        intents.members = True  # privileged — enable "Server Members Intent" in the portal
        super().__init__(intents=intents)

        self._cfg = cfg
        self._campaign = Campaign(cfg.campaigns_root, cfg.campaign)
        self._campaign.ensure_dirs()
        self._transcript = RollingTranscript()
        self._session_log = SessionLog(self._campaign.new_session_log_path())
        self._grok = Grok(cfg.xai_api_key, cfg.grok_text_model)   # fast, at the table
        self._claude = Claude(cfg.anthropic_api_key, cfg.recap_model)  # recaps (reasoning)
        self._stt: STTManager | None = None
        self._proactive: ProactiveEngine | None = None
        self._vc: voice_recv.VoiceRecvClient | None = None

    async def on_ready(self) -> None:
        logger.info(f"Logged in as {self.user} | campaign={self._cfg.campaign}")

        if not discord.opus.is_loaded():
            try:
                discord.opus._load_default()  # bundled libopus on Windows/macOS
            except Exception as e:
                logger.error(f"Could not load opus — voice decode will fail: {e}")

        loop = asyncio.get_running_loop()
        self._stt = STTManager(self._cfg.deepgram_api_key, loop, self._on_final_utterance)

        # Cross-session memory: carry the most recent recap into this session's context.
        memory = sessions.load_memory(self._campaign, n=1)
        if memory:
            logger.info("Loaded prior-session recap into context.")

        # Knowledge pack (Phase 3): ground suggestions in the campaign's books/notes.
        store = KnowledgeStore(self._campaign.index)
        if store.load() and len(store) > 0:
            logger.info(f"Knowledge pack: {len(store)} chunks loaded.")
        else:
            store = None

        self._proactive = ProactiveEngine(
            self._grok, build_system_prompt(memory), self._transcript, self._post_to_dm,
            store=store,
        )
        self._proactive.start()

        voice_channel = self.get_channel(self._cfg.voice_channel_id)
        if voice_channel is None:
            logger.error(f"Voice channel {self._cfg.voice_channel_id} not found — check the ID.")
            return
        self._vc = await voice_channel.connect(cls=voice_recv.VoiceRecvClient)
        self._vc.listen(voice_recv.BasicSink(self._on_audio))
        logger.info(
            f"Listening in '{voice_channel.name}'; session log -> {self._session_log.path}"
        )
        await self._post_to_dm(
            "🎲 DM companion online — listening to the table. I'll quietly drop notes here."
        )

    def _on_audio(self, user, data: voice_recv.VoiceData) -> None:
        # Runs on Discord's audio-receive thread; hand off to the loop via STTManager.
        if user is None or not data.pcm or self._stt is None:
            return
        speaker = getattr(user, "display_name", None) or getattr(user, "name", "Unknown")
        self._stt.feed(user.id, speaker, data.pcm)

    async def _on_final_utterance(self, utt: Utterance) -> None:
        self._transcript.add(utt)
        self._session_log.append(utt)
        logger.debug(f"transcript | {utt.speaker}: {utt.text}")
        if self._proactive:
            self._proactive.notify()

    async def _post_to_dm(self, text: str) -> None:
        channel = self.get_channel(self._cfg.dm_assist_channel_id)
        if channel is None:
            logger.error(f"DM-assist channel {self._cfg.dm_assist_channel_id} not found.")
            return
        await channel.send(text)

    async def close(self) -> None:
        if self._proactive:
            await self._proactive.stop()
        if self._stt:
            await self._stt.close_all()

        # Session end: summarize this session into a recap for next time.
        try:
            path = await sessions.make_recap(self._claude, self._campaign, self._session_log.path)
            if path:
                logger.info(f"Saved session recap -> {path}")
                await self._post_to_dm("Session recap saved for next time.")
        except Exception as e:
            logger.warning(f"recap generation failed: {e}")

        if self._vc:
            await self._vc.disconnect()
        logger.info(
            f"Shutting down. Grok(table): {self._grok.usage.summary()} | "
            f"Claude(recap): {self._claude.usage.summary()}"
        )
        await super().close()


def main() -> None:
    cfg = load_config()
    CompanionBot(cfg).run(cfg.discord_bot_token, log_handler=None)
