# DM Voice Latency Experiment

Can an AI NPC react to table conversation *fast enough to feel human*? A
cascaded voice pipeline (STT → LLM → TTS) takes ~1s to produce a real answer —
long enough to feel like dead air. This experiment demonstrates the fix real
voice agents use: **don't shrink the latency, mask it** behind an instant,
in-character filler ("Hmm, let me think...") while the real response is produced
concurrently.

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

## Run it (no API keys)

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
| `src/dm_assistant/personas.py` | NPCs + their in-character filler banks |
| `src/dm_assistant/audio_sapi.py` | Zero-dep Windows speech output |
| `src/demo_simulated.py` | Runnable A/B demo |
| `src/pipecat_agent.py` | Reference: the same pattern wired to real providers via Pipecat |

## From experiment to real-time

`src/pipecat_agent.py` sketches the production path: a real
[Pipecat](https://github.com/pipecat-ai/pipecat) pipeline with streaming
Deepgram STT, an LLM, and Cartesia TTS, plus semantic turn detection. The
orchestration pattern is identical — only the services change.
