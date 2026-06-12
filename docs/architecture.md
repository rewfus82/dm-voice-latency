# Architecture & latency budget

## The problem

Human conversational turn-taking has gaps of ~200ms. A cascaded voice pipeline
can't hit that for a *reasoned* answer:

| Stage | Typical streaming latency (2026) |
|---|---|
| STT interim transcript | ~100–300ms after each word |
| Turn detection fires | ~50–200ms after speech stops |
| Gate ("is this for me?") | ~80ms |
| Retrieval (MCP / vectors) | ~150ms |
| LLM time-to-first-token | ~400–700ms |
| TTS time-to-first-byte | ~250–350ms |
| **Total to first real audio** | **~1.0–1.5s** |

That ~1s is perceived as the NPC ignoring the player. Speech-to-speech models
(GPT Realtime, Gemini Live) get this lower (~300–800ms) but trade away control
over retrieval and per-character voice, which is exactly what a DM NPC needs.

## The fix: mask, don't shrink

We can't make the LLM faster, but we can give the NPC something instant and
in-character to say while the real answer cooks. Humans do this constantly
("hmm," "well now," a thoughtful grunt). Because the filler is *written in the
NPC's voice*, it reads as character, not as a system stalling.

```
                       ┌───────────────── filler path (~0.12s) ─────────────┐
turn-detect fires ─────┤                                                     ├──▶ Mouth ──▶ speaker
                       └── gate ─ retrieve ─ LLM ─ TTS (streamed, ~1.0s+) ───┘   (serial)
```

Both paths run concurrently and feed one serial `Mouth` (an NPC says one thing
at a time). Filler is launched first and is ~8× faster, so it always reaches the
Mouth ahead of the real response. Perceived dead air collapses to the filler's
time-to-first-byte (~0.12s).

### Why stream the response too

The LLM emits sentence-by-sentence and each sentence is sent to TTS as it
arrives, so the real answer starts ~one-sentence-of-generation after the filler
rather than after the *whole* reply is written. Without this, the gap between
filler and answer would be large enough to notice.

## The hard parts this experiment deliberately stubs

This repo isolates the *masking* mechanism. A production NPC also needs:

1. **Turn detection.** Deciding *when* the player is done. A silence timer makes
   the NPC either interrupt or lag. Semantic turn detection (LiveKit's model,
   Deepgram's, or a fast LLM classifier) predicts completion from content +
   prosody. This is the "predictive listening" lever.
2. **The gate.** At a 4-player table, an NPC that answers everything is
   unusable. A cheap classifier decides "was this addressed to me / is it my
   turn?" before the expensive response path runs. Stubbed to always-true here.
3. **Barge-in.** If the player talks over the NPC, the Mouth must flush its
   queue and stop instantly. Keep fillers ultra-short so being barged over them
   feels natural.
4. **False turn-ends.** The cost of masking: once the NPC says "Hmm—", it has
   committed. If the player wasn't actually done, the NPC must bail gracefully.
   Mitigation: short, non-committal fillers + a confidence threshold on turn
   detection before the filler is allowed to fire.
5. **Speculative generation.** Start the response path on a high-confidence
   *partial* transcript before the turn formally ends; cancel if the player
   keeps going. Pre-pays the latency; the filler covers cases you couldn't
   speculate.
6. **Diarization.** Tracking which human said what, if the NPC should remember.

## Mapping to real services

| Mock | Real drop-in |
|---|---|
| `FillerService` | Pre-rendered audio clips, or low-TTFB TTS (Cartesia) |
| `MockLLM.gate` | Haiku-class classifier |
| `MockLLM.retrieve` | MCP server over campaign notes / rules / monster stats |
| `MockLLM.stream` | Streaming LLM client (sentence-chunked) |
| `MockTTS` | Cartesia / ElevenLabs streaming TTS |
| `Mouth` + transport | Pipecat / LiveKit Agents (handles WebRTC, VAD, barge-in) |

The `Orchestrator` itself does not change when you swap mocks for real clients —
that separation is the point.
