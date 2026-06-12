"""DM voice latency experiment — concurrent filler + response orchestration.

The interesting module is `orchestrator`, which implements the latency-masking
pattern: when a player finishes speaking, an in-character *filler* utterance and
the *real* response pipeline are launched concurrently. The filler reaches the
NPC's "mouth" almost instantly, hiding the ~1s the real answer takes to produce.
"""

__all__ = ["orchestrator", "mock_services", "personas", "audio_sapi"]
