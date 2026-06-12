"""Per-speaker streaming STT via Deepgram's raw WebSocket.

Discord hands us decoded PCM per user (48 kHz, 16-bit, stereo). We downmix to mono
and stream each speaker to their own Deepgram connection, opened lazily on first audio
and closed after a short silence — so STT bills only while someone is actually talking.
Diarization is free: the speaker label is the Discord user.

The voice-receive callback runs on Discord's audio thread, so audio is bridged onto the
asyncio loop with ``call_soon_threadsafe``; all stream bookkeeping happens on the loop.
"""

from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable
from urllib.parse import urlencode

import numpy as np
from loguru import logger
from websockets.asyncio.client import connect as ws_connect

from .transcript import Utterance

_DG_PARAMS = {
    "model": "nova-3",
    "encoding": "linear16",
    "sample_rate": "48000",
    "channels": "1",
    "interim_results": "true",
    "smart_format": "true",
    "punctuate": "true",
    "endpointing": "300",
}
_DG_URL = "wss://api.deepgram.com/v1/listen?" + urlencode(_DG_PARAMS)

OnFinal = Callable[[Utterance], Awaitable[None]]


def _downmix_to_mono(stereo_pcm: bytes) -> bytes:
    samples = np.frombuffer(stereo_pcm, dtype=np.int16)
    if samples.size % 2:
        samples = samples[:-1]
    mono = samples.reshape(-1, 2).mean(axis=1).astype(np.int16)
    return mono.tobytes()


class _SpeakerStream:
    """One Deepgram connection for one speaker; idle-closes itself."""

    def __init__(self, api_key: str, speaker: str, on_final: OnFinal, on_done, idle_secs: float):
        self._api_key = api_key
        self._speaker = speaker
        self._on_final = on_final
        self._on_done = on_done
        self._idle = idle_secs
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._task = asyncio.create_task(self._run())

    def push(self, mono_pcm: bytes) -> None:
        self._queue.put_nowait(mono_pcm)

    async def _run(self) -> None:
        try:
            async with ws_connect(
                _DG_URL, additional_headers={"Authorization": f"Token {self._api_key}"}
            ) as ws:
                receiver = asyncio.create_task(self._receive(ws))
                try:
                    while True:
                        try:
                            chunk = await asyncio.wait_for(self._queue.get(), timeout=self._idle)
                        except asyncio.TimeoutError:
                            break  # silence — close this speaker's stream
                        await ws.send(chunk)
                finally:
                    try:
                        await ws.send(json.dumps({"type": "CloseStream"}))
                        await asyncio.wait_for(receiver, timeout=1.5)  # drain final results
                    except (asyncio.TimeoutError, Exception):
                        receiver.cancel()
        except Exception as e:
            logger.warning(f"stt[{self._speaker}]: stream error: {e}")
        finally:
            self._on_done(self)

    async def _receive(self, ws) -> None:
        async for message in ws:
            try:
                data = json.loads(message)
            except (ValueError, TypeError):
                continue
            if data.get("type") != "Results":
                continue
            try:
                text = data["channel"]["alternatives"][0].get("transcript", "").strip()
            except (KeyError, IndexError):
                continue
            if text and data.get("is_final"):
                utt = Utterance.now(self._speaker, text)
                asyncio.create_task(self._on_final(utt))


class STTManager:
    def __init__(self, api_key: str, loop: asyncio.AbstractEventLoop, on_final: OnFinal,
                 idle_secs: float = 1.5):
        self._api_key = api_key
        self._loop = loop
        self._on_final = on_final
        self._idle = idle_secs
        self._streams: dict[int, _SpeakerStream] = {}

    def feed(self, user_id: int, speaker: str, stereo_pcm: bytes) -> None:
        """Called from Discord's audio thread."""
        mono = _downmix_to_mono(stereo_pcm)
        self._loop.call_soon_threadsafe(self._route, user_id, speaker, mono)

    def _route(self, user_id: int, speaker: str, mono: bytes) -> None:
        stream = self._streams.get(user_id)
        if stream is None:
            stream = _SpeakerStream(
                self._api_key, speaker, self._on_final, self._drop, self._idle
            )
            self._streams[user_id] = stream
        stream.push(mono)

    def _drop(self, stream: _SpeakerStream) -> None:
        for uid, s in list(self._streams.items()):
            if s is stream:
                del self._streams[uid]

    async def close_all(self) -> None:
        for stream in list(self._streams.values()):
            stream._task.cancel()
        self._streams.clear()
