# DM Voice — real-time RPG voice tooling

Two things live here:

1. **Dungeon Master companion (Discord)** — `src/dm_companion/` — the current focus.
   A Discord bot that joins your table's voice channel, hears **every** player, and
   quietly feeds *you* (the DM) private text help. See below.
2. **Voice latency experiments** — `src/pipecat_agent.py`, `src/grok_agent.py`, and the
   offline A/B demo — earlier local 1:1 voice agents exploring the latency-masking trick.
   Documented further down.

---

## Dungeon Master companion (Discord)

A bot that sits in the table's voice channel and **proactively** posts short, useful
notes (rules, stats, lore, reminders, suggestions) to a **private channel only you read** —
silent by default. **No TTS** (text only).

**Two brains:** **Grok** (fast) for the live at-the-table loop where latency rules;
**Claude** (Sonnet for plan mode, Haiku for recaps) for the thinking work — design, candid
critique, summaries — where quality matters more than speed.

**Diarization is free.** Discord delivers a *separate audio stream per user*, so "who
said what" is just their Discord identity — no acoustic diarization.

```
Discord voice channel ──(per-user PCM)──▶ Deepgram STT (per speaker)
   └─ rolling diarized transcript + session log (campaigns/<name>/sessions/*.jsonl)
        └─ proactive engine (debounce · rate-limit · de-dupe)
             └─ Grok 4.1 Fast ──▶ one short line, or nothing ──▶ #dm-assist (DM only)
```

### Run it

```powershell
.venv\Scripts\activate
pip install -r requirements-companion.txt    # discord.py + voice-recv + PyNaCl
python -m dm_companion
```

`.env` needs: `DISCORD_BOT_TOKEN`, `DISCORD_VOICE_CHANNEL_ID`, `DM_ASSIST_CHANNEL_ID`,
plus the `XAI_API_KEY` and `DEEPGRAM_API_KEY` you already have. (`GROK_TEXT_MODEL`
defaults to `grok-4-1-fast`.) See `.env.example`.

### One-time Discord setup

1. Create an application + **bot** in the Discord Developer Portal; under *Bot*, enable
   the **Server Members Intent** (and Voice State). Copy the **bot token**.
2. Invite the bot to your server with **Connect** (voice) + **Read/Send Messages** perms.
3. Make a private **#dm-assist** text channel only you can read; copy its ID and the
   voice channel's ID (Discord → Developer Mode → right-click → Copy ID).
4. **ffmpeg** is recommended on PATH (`winget install Gyan.FFmpeg`) — needed for audio
   playback in a later phase; voice *receive* decodes Opus via the bundled libopus.

### Test it without Discord

The brain + proactive engine run offline against a scripted table conversation — only
`XAI_API_KEY` needed, no bot/Deepgram:

```powershell
python -m dm_companion.knowledge.ingest [campaign]   # index assets/ into a knowledge pack
python -m dm_companion.dryrun                         # see what it would post; tune the playbook
python -m dm_companion.recap [campaign]               # summarize the latest session into a recap
```

### Knowledge pack (ground it in YOUR books/lore)

Drop your materials — `.md` / `.txt` / `.pdf` / `.docx` — into `campaigns/<name>/assets/`
(subfolders fine), then `python -m dm_companion.knowledge.ingest <name>`. The bot retrieves
the most relevant chunks each turn and **prefers your material over the model's defaults,
citing the source**. It's ruleset-agnostic: swap the folder for any system — no code changes.
(Image/audio ingestion is a later sub-phase.)

### Plan mode — edit the campaign *with* the assistant

```powershell
python -m dm_companion.plan [campaign]
```

Discuss your rules/lore/NPCs; when you agree on a change the assistant proposes a diff and
writes it (to `.md`/`.txt` in `assets/`) **only on your approval**, then re-indexes. It's a
candid design partner — it'll tell you when a rule is unclear, contradictory, or unbalanced
and suggest a fix, not just comply.

### Status

**Phases 1–3 are in.** Phase 1 = the core listening loop. Phase 2 = cross-session memory
(structured recaps written at session end, loaded as *"previously in this campaign…"* next
time, in the cached prefix). Phase 3 = the pluggable knowledge pack above. The rest of the
roadmap — game-state tracking, slash commands, and media generation — is in the plan file.

---

## Voice latency experiments (earlier work)

Can a voice assistant react *fast enough to feel human*? A cascaded voice
pipeline (STT → LLM → TTS) takes ~1s to produce a real answer — long enough to
feel like dead air. This experiment demonstrates the fix real voice agents use:
**don't shrink the latency, mask it** behind an instant filler ("Hmm, let me
think...") while the real response is produced concurrently.

It comes in two parts: an **offline A/B demo** that proves the trick with zero
keys, and a **live voice assistant** you actually talk to over a microphone
(Deepgram + Claude + ElevenLabs).

## The result

```
=== NAIVE (response only) ===
    [ 1.12s] response | A rainbow forms when sunlight passes through raindrops.
    ...
    -> perceived dead air: 1.12s

=== MASKED (filler + response) ===
    [ 0.12s] FILLER   | Good question.
    [ 1.12s] response | A rainbow forms when sunlight passes through raindrops.
    ...
    -> perceived dead air: 0.12s
```

Same real work; perceived "the assistant is ignoring me" pause drops from
**1.12s to 0.12s**.

## Run the offline A/B demo (no API keys)

```bash
python src/demo_simulated.py                 # print the A/B timeline
python src/demo_simulated.py --audio         # also speak aloud (Windows SAPI)
python src/demo_simulated.py --say "Why is the sky blue?"
```

The demo uses mock STT/LLM/TTS with latencies tuned to real 2026 streaming
providers (see `src/dm_assistant/mock_services.py`). Audio output uses Windows'
built-in SAPI voice, so `--audio` needs nothing installed.

## How it works

When the speaker's turn ends, the orchestrator launches two producers at once:

```
turn ends
  ├─ filler path :  pick instant filler line ─▶ TTS          (~0.12s)  ─┐
  └─ response path: gate ─▶ retrieve ─▶ LLM ─▶ TTS (streamed) (~1.0s+) ─┤
                                                                        ▼
                                                          Mouth (serial audio)
                                            plays filler first, then real answer
```

The filler reaches the single `Mouth` first and starts playing immediately; the
real response streams in behind it sentence-by-sentence. See
[`docs/architecture.md`](docs/architecture.md) for the full latency budget and
the design tradeoffs (turn detection, barge-in, false turn-ends).

## Layout

| Path | What |
|---|---|
| `src/dm_assistant/orchestrator.py` | **The core** — concurrent filler + response, serial Mouth |
| `src/dm_assistant/mock_services.py` | Fake STT/LLM/TTS with realistic latency; swap for real clients |
| `src/dm_assistant/personas.py` | Filler banks + persona helper (also used by the offline demo) |
| `src/dm_assistant/assistant.py` | Live assistant: system prompt, voice catalog, `set_voice` tool |
| `src/dm_assistant/audio_sapi.py` | Zero-dep Windows speech output (offline demo) |
| `src/dm_assistant/filler.py` | Live filler injector + transcript tap (Pipecat `FrameProcessor`s) |
| `src/dm_assistant/half_duplex.py` | Mutes the mic while speaking (echo fix for open speakers) |
| `src/demo_simulated.py` | Offline A/B demo |
| `src/pipecat_agent.py` | **Cascaded live assistant** — mic → Deepgram → Claude → ElevenLabs |
| `src/grok_agent.py` | **Grok speech-to-speech** — one model, audio in/out (faster) |

## Run the live voice assistant (real mic + keys)

You talk into your mic; a voice assistant talks back, with the filler masking
Claude's latency live. It's a normal assistant you reshape by talking to it — tell
it **how to talk** ("be more casual", "talk like a stern lawyer") and it adapts,
and ask it to **change its voice** ("use a softer voice", "a deeper voice") and it
switches the ElevenLabs voice live via a tool call. Needs three keys (Anthropic,
Deepgram, ElevenLabs).

```
mic ─▶ Deepgram STT ─▶ Claude (+ set_voice tool) ─▶ FillerInjector ─▶ ElevenLabs TTS ─▶ speaker
                                                        │
                                          instant filler masks Claude's latency
```

**Pipecat needs Python 3.11–3.13 (not 3.14)**, so use a 3.13 virtualenv:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt          # Pipecat + Deepgram/ElevenLabs/Anthropic
copy .env.example .env                    # then fill in your three keys + a starting voice id
python src/pipecat_agent.py               # speak; Ctrl+C to stop
```

Config in `.env`: `LLM_MODEL` (`claude-opus-4-8` best quality, `claude-haiku-4-5`
faster/cheaper), `ELEVENLABS_VOICE_ID` (starting voice), and `FILLER_CONTEXTUAL=1`
to make the filler react to your words. Barge-in (talk over it to cut it off) and
semantic turn detection come from Pipecat's Silero VAD + local Smart Turn model.
Cost at dev scale is a few cents per session.

On open **speakers** the mic can hear the assistant and reply to itself (echo
loop). Either use headphones, or set `HALF_DUPLEX=1` to mute the mic while it
speaks (you lose barge-in). Pick a specific mic/speaker with `AUDIO_INPUT_DEVICE`
/ `AUDIO_OUTPUT_DEVICE` — run `python src/pipecat_agent.py --list-devices` for the
index numbers.

## Faster alternative: Grok speech-to-speech (`src/grok_agent.py`)

The cascaded agent masks ~1s of latency. A native **speech-to-speech** model
removes most of it instead: xAI's Grok Voice Agent API takes audio in and emits
audio out from one model over a WebSocket (~sub-1s), so there's nothing to mask —
no Deepgram, no ElevenLabs, no filler.

```
mic ─▶ Grok Realtime (audio in → audio out) ─▶ speaker
```

```powershell
# set XAI_API_KEY (and optionally GROK_VOICE=Ara|Rex|Sal|Eve|Leo) in .env
python src/grok_agent.py
```

You still reshape *how* it talks by asking ("be more casual"); the voice is one of
Grok's, fixed per session via `GROK_VOICE`. The tradeoff vs. the cascaded agent:
much faster and simpler, but you give up the swappable brain, the ElevenLabs voice
catalog + `set_voice` tool, and the latency-masking that makes the cascaded version
an interesting build. Same `AUDIO_*` / `HALF_DUPLEX` options apply.

See [`docs/architecture.md`](docs/architecture.md) for the full latency budget
and the design tradeoffs (turn detection, barge-in, false turn-ends), and the
deferred milestones: an MCP lore/rules server, and a "is this addressed to me?"
gate for multi-player tables.
