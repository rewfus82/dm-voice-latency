# DM Voice Latency Experiment

Can an AI NPC react to table conversation *fast enough to feel human*? A
cascaded voice pipeline (STT → LLM → TTS) takes ~1s to produce a real answer —
long enough to feel like dead air. This experiment demonstrates the fix real
voice agents use: **don't shrink the latency, mask it** behind an instant,
in-character filler ("Hmm, let me think...") while the real response is produced
concurrently.

It comes in two parts: an **offline A/B demo** that proves the trick with zero
keys, and a **live voice NPC** you actually talk to over a microphone (Deepgram +
Claude + ElevenLabs).

## The result

```
=== NAIVE (response only) ===
    [ 1.11s] response | Aye, the old mine to the north.
    ...
    -> perceived dead air: 1.11s

=== MASKED (filler + response) ===
    [ 0.12s] FILLER   | Now there's a question.
    [ 1.66s] response | Aye, the old mine to the north.
    ...
    -> perceived dead air: 0.12s
```

Same real work; perceived "the NPC is ignoring me" pause drops from **1.11s to
0.12s**.

## Run the offline A/B demo (no API keys)

```bash
python src/demo_simulated.py                 # print the A/B timeline
python src/demo_simulated.py --audio         # also speak aloud (Windows SAPI)
python src/demo_simulated.py --npc sybil --say "What of the northern mine?"
```

The demo uses mock STT/LLM/TTS with latencies tuned to real 2026 streaming
providers (see `src/dm_assistant/mock_services.py`). Audio output uses Windows'
built-in SAPI voice, so `--audio` needs nothing installed.

## How it works

When the player's turn ends, the orchestrator launches two producers at once:

```
turn ends
  ├─ filler path :  pick in-character line ─▶ TTS            (~0.12s)  ─┐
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
| `src/dm_assistant/personas.py` | NPCs: filler banks + in-character system prompts |
| `src/dm_assistant/audio_sapi.py` | Zero-dep Windows speech output (offline demo) |
| `src/dm_assistant/filler.py` | Live filler injector (Pipecat `FrameProcessor`) |
| `src/demo_simulated.py` | Offline A/B demo |
| `src/pipecat_agent.py` | **Live voice NPC** — real mic → Claude → voice |

## Run the live voice NPC (real mic + keys)

You talk into your mic; an in-character NPC talks back, with the filler masking
Claude's latency live. Needs three keys (Anthropic, Deepgram, ElevenLabs).

```
mic ─▶ Deepgram STT ─▶ FillerInjector ─▶ Claude ─▶ ElevenLabs TTS ─▶ speaker
                          │
                instant in-character filler masks Claude's latency
```

**Pipecat needs Python 3.11–3.13 (not 3.14)**, so use a 3.13 virtualenv:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt          # Pipecat + Deepgram/ElevenLabs/Anthropic
copy .env.example .env                    # then fill in your three keys + a voice id
python src/pipecat_agent.py               # speak; Ctrl+C to stop
```

Config lives in `.env`: `NPC` (`tom`|`sybil`) and `LLM_MODEL`
(`claude-opus-4-8` for best quality, `claude-haiku-4-5` for faster/cheaper).
Barge-in (talk over the NPC to cut it off) and semantic turn detection come from
Pipecat's Silero VAD + local Smart Turn model. Cost at dev scale is a few cents
per session.

See [`docs/architecture.md`](docs/architecture.md) for the full latency budget
and the design tradeoffs (turn detection, barge-in, false turn-ends), and the
deferred milestones: an MCP lore/rules server, and a "is this addressed to me?"
gate for multi-player tables.
