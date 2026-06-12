"""Zero-dependency speech output via Windows SAPI (System.Speech).

Spins up ONE long-lived PowerShell process and feeds it lines to speak, so we
pay the ~300ms interpreter startup once rather than per utterance. Each request
is spoken synchronously by the worker, which then prints a DONE marker we wait
on. If anything here fails (non-Windows, no SAPI), callers fall back to the
print-only timing mode — the experiment still demonstrates the effect.
"""

from __future__ import annotations

import asyncio
import sys

# A tiny REPL: read a line, un-escape newlines, speak it, signal DONE.
_WORKER = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = 1
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line -or $line -eq '__QUIT__') { break }
  $text = $line -replace '<NL>', "`n"
  if ($text.Trim().Length -gt 0) { $s.Speak($text) }
  [Console]::Out.WriteLine('__DONE__'); [Console]::Out.Flush()
}
"""


class SapiSpeaker:
    """Async wrapper around a persistent SAPI worker process."""

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()

    @property
    def available(self) -> bool:
        return sys.platform == "win32"

    async def start(self) -> None:
        if not self.available:
            raise RuntimeError("SAPI speech output is only available on Windows.")
        self._proc = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-NonInteractive", "-Command", _WORKER,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )

    async def speak(self, text: str) -> None:
        """Speak `text`, blocking (async) until the worker finishes uttering it."""
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("SapiSpeaker not started.")
        payload = text.replace("\r", " ").replace("\n", "<NL>")
        async with self._lock:
            self._proc.stdin.write((payload + "\n").encode("utf-8", "ignore"))
            await self._proc.stdin.drain()
            while True:
                line = await self._proc.stdout.readline()
                if not line or line.strip() == b"__DONE__":
                    break

    async def close(self) -> None:
        if self._proc and self._proc.stdin:
            try:
                self._proc.stdin.write(b"__QUIT__\n")
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                self._proc.kill()
