"""Voice latency experiment — concurrent filler + response orchestration.

The interesting module is `orchestrator`, which implements the latency-masking
pattern: when someone finishes speaking, an instant *filler* utterance and the
*real* response pipeline are launched concurrently. The filler reaches the
assistant's "mouth" almost instantly, hiding the ~1s the real answer takes to
produce.
"""

__all__ = ["orchestrator", "mock_services", "personas", "audio_sapi"]
