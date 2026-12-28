#!/usr/bin/env python3
"""Non-blocking macOS audio feedback & escalating-pitch progress tones for UU340 Studio."""
from __future__ import annotations

import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

N_STEPS = 24
_TONE_DIR = Path(__file__).resolve().parent / "data" / "tones"
_TONE_FILES: list[Path] = []
sound_enabled = True


def _ensure_tones() -> list[Path]:
    global _TONE_FILES
    if _TONE_FILES and all(p.is_file() for p in _TONE_FILES):
        return _TONE_FILES
    _TONE_DIR.mkdir(parents=True, exist_ok=True)
    sr = 22050
    dur = 0.052
    n_samp = int(sr * dur)
    fade = int(sr * 0.006)
    out: list[Path] = []
    for i in range(N_STEPS):
        fp = _TONE_DIR / f"step_{i:02d}.wav"
        if not fp.is_file():
            freq = 440.0 * (2.0 ** ((3 + i) / 12.0))  # C5 -> B6/C7 smooth chromatic climb
            buf = bytearray()
            for k in range(n_samp):
                env = 1.0
                if k < fade:
                    env = k / fade
                elif k > n_samp - fade:
                    env = (n_samp - k) / fade
                val = int(12500 * env * math.sin(2.0 * math.pi * freq * k / sr))
                buf += struct.pack("<h", val)
            with wave.open(str(fp), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(bytes(buf))
        out.append(fp)
    _TONE_FILES = out
    return out


def chime(name: str) -> None:
    if not sound_enabled or sys.platform != "darwin":
        return
    try:
        subprocess.Popen(
            ["/usr/bin/afplay", f"/System/Library/Sounds/{name}.aiff"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def progress_tone(step_idx: int) -> None:
    """Play one ascending tone in [0, N_STEPS-1] asynchronously."""
    if not sound_enabled or sys.platform != "darwin":
        return
    try:
        tones = _ensure_tones()
        idx = max(0, min(len(tones) - 1, int(step_idx)))
        subprocess.Popen(
            ["/usr/bin/afplay", str(tones[idx])],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass
