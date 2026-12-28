"""Pure NumPy procedural editorial sound effects + subtle warm preview bed (zero copyright risk)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000


def _save_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(samples, -1.0, 1.0)
    data = (pcm * 32767.0).astype(np.int16)
    ch = 1 if data.ndim == 1 else data.shape[1]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(data.tobytes())
    return path


def _lowpass_moving_avg(x: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return x
    kernel = np.ones(k, dtype=np.float32) / k
    return np.convolve(x, kernel, mode="same")


def make_sfx(name: str) -> np.ndarray:
    """Generate a mono float32 editorial SFX at 48kHz."""
    rng = np.random.default_rng(42)
    if name == "whoosh":
        n = int(SR * 0.28)
        t = np.linspace(0, 1, n, dtype=np.float32)
        noise = rng.normal(0, 1, n).astype(np.float32)
        # Paper turn sweep
        low = _lowpass_moving_avg(noise, 18)
        mid = _lowpass_moving_avg(noise, 6)
        env = np.maximum(0.0, np.sin(np.pi * t)) ** 1.6
        return (low * 0.55 + mid * 0.45) * env * 0.55

    if name == "whoosh_soft":
        n = int(SR * 0.20)
        t = np.linspace(0, 1, n, dtype=np.float32)
        noise = rng.normal(0, 1, n).astype(np.float32)
        env = np.maximum(0.0, np.sin(np.pi * t)) ** 2.0
        return _lowpass_moving_avg(noise, 24) * env * 0.42

    if name == "tick":
        # Warm wooden metronome click
        n = int(SR * 0.065)
        t = np.arange(n, dtype=np.float32) / SR
        env = np.exp(-t * 95.0)
        sig = np.sin(2 * np.pi * 880 * t) * 0.6 + np.sin(2 * np.pi * 1760 * t) * 0.25
        return sig * env * 0.55

    if name == "tick_soft":
        n = int(SR * 0.045)
        t = np.arange(n, dtype=np.float32) / SR
        env = np.exp(-t * 120.0)
        return np.sin(2 * np.pi * 660 * t) * env * 0.30

    if name == "chime":
        # Warm major-9th felt bell / marimba payoff
        n = int(SR * 0.72)
        t = np.arange(n, dtype=np.float32) / SR
        freqs = (523.25, 659.25, 783.99, 1174.66)  # C5, E5, G5, D6
        sig = np.zeros(n, dtype=np.float32)
        for i, f in enumerate(freqs):
            delay = i * 0.032
            tt = np.maximum(0.0, t - delay)
            active = (t >= delay).astype(np.float32)
            env = np.exp(-tt * 5.6) * (1.0 - np.exp(-tt * 180.0)) * active
            sig += (np.sin(2 * np.pi * f * tt) + 0.18 * np.sin(2 * np.pi * f * 2 * tt)) * env * (0.30 / (1 + i * 0.15))
        return np.clip(sig, -0.95, 0.95)

    if name == "stamp":
        # Crisp pen-on-paper double stroke
        n = int(SR * 0.16)
        t = np.arange(n, dtype=np.float32) / SR
        noise = _lowpass_moving_avg(rng.normal(0, 1, n).astype(np.float32), 10)
        e1 = np.exp(-((t - 0.03) ** 2) / (2 * 0.012 ** 2))
        e2 = np.exp(-((t - 0.10) ** 2) / (2 * 0.016 ** 2))
        thump = np.sin(2 * np.pi * 160 * t) * np.exp(-t * 48.0) * 0.35
        return (noise * (e1 + 0.8 * e2) * 0.7 + thump) * 0.65

    if name == "pop":
        n = int(SR * 0.12)
        t = np.arange(n, dtype=np.float32) / SR
        freq = 320.0 + 420.0 * (1.0 - np.exp(-t * 36.0))
        phase = 2 * np.pi * np.cumsum(freq) / SR
        env = np.exp(-t * 34.0) * (1.0 - np.exp(-t * 250.0))
        return np.sin(phase) * env * 0.48

    # fallback gentle tap
    n = int(SR * 0.05)
    t = np.arange(n, dtype=np.float32) / SR
    return np.sin(2 * np.pi * 520 * t) * np.exp(-t * 90.0) * 0.25


def cached_sfx(name: str, cache_dir: Path) -> np.ndarray:
    """Load or synthesize & cache SFX WAV in cache_dir/sfx/."""
    path = cache_dir / "sfx" / f"{name}.wav"
    if path.exists():
        with wave.open(str(path), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32767.0
    sig = make_sfx(name).astype(np.float32)
    _save_wav(path, sig)
    return sig


def ambient_bed(duration_s: float, seed: int = 7) -> np.ndarray:
    """Warm, calm editorial felt-pad chord progression (stereo float32) used in silent TTS preview renders."""
    n = max(1, int(round(duration_s * SR)))
    t = np.arange(n, dtype=np.float32) / SR
    # Soft editorial chords: Fmaj7 -> G6 -> Em7 -> Am9 (each 4s, gentle loop)
    chords = [
        (174.61, 220.00, 261.63, 329.63),
        (196.00, 246.94, 293.66, 329.63),
        (164.81, 196.00, 246.94, 293.66),
        (110.00, 220.00, 261.63, 329.63),
    ]
    out_l = np.zeros(n, dtype=np.float32)
    out_r = np.zeros(n, dtype=np.float32)
    bar_s = 4.0
    idx = 0
    pos = 0.0
    while pos < duration_s:
        chord = chords[idx % len(chords)]
        start = int(pos * SR)
        end = min(n, int((pos + bar_s + 0.6) * SR))
        length = end - start
        if length > 0:
            lt = np.arange(length, dtype=np.float32) / SR
            attack = np.minimum(1.0, lt / 0.45)
            release = np.exp(-np.maximum(0.0, lt - 0.3) * 0.65)
            env = attack * release
            for j, f in enumerate(chord):
                pan = 0.35 + 0.3 * (j / max(1, len(chord) - 1))
                tone = (np.sin(2 * np.pi * f * lt) + 0.14 * np.sin(2 * np.pi * f * 2.002 * lt)) * env * 0.11
                out_l[start:end] += tone * (1.0 - pan)
                out_r[start:end] += tone * pan
        pos += bar_s
        idx += 1
    stereo = np.stack([out_l, out_r], axis=1)
    # gentle fade-in
    fi = min(n, int(SR * 0.25))
    if fi > 0:
        stereo[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    # gentle fade-out at end
    fo = min(n, int(SR * 0.35))
    if fo > 0:
        stereo[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    return stereo
