"""Timeline audio mixer + two-pass FFmpeg EBU R128 loudness mastering to -16 +/- 1 LUFS."""
from __future__ import annotations

import json
import re
import subprocess
import wave
from pathlib import Path

import numpy as np

from .sfx import SR, ambient_bed, cached_sfx


def _read_wav_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32767.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data


def _write_wav_stereo(path: Path, stereo: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(stereo, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def _parse_loudnorm_json(stderr: str) -> dict:
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.S)
    if not m:
        raise RuntimeError(f"failed to parse loudnorm JSON from ffmpeg stderr:\n{stderr[-600:]}")
    return json.loads(m.group(0))


def _load_bgm(music_dir: Path, total_samples: int, gain_db: float) -> np.ndarray | None:
    if not music_dir.is_dir():
        return None
    tracks = sorted(p for p in music_dir.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"})
    if not tracks:
        return None
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-stream_loop", "-1", "-i", str(tracks[0]),
        "-t", f"{total_samples / SR:.3f}",
        "-f", "f32le", "-ac", "2", "-ar", str(SR), "-",
    ]
    res = subprocess.run(cmd, capture_output=True, check=True)
    arr = np.frombuffer(res.stdout, dtype=np.float32).reshape(-1, 2)
    if len(arr) < total_samples:
        pad = np.zeros((total_samples - len(arr), 2), dtype=np.float32)
        arr = np.vstack([arr, pad])
    gain = 10 ** (gain_db / 20.0)
    return arr[:total_samples] * gain


def _fade_edges(arr: np.ndarray, fi_s: float = 0.015, fo_s: float = 0.020) -> np.ndarray:
    out = arr.copy()
    fi = min(len(out), int(SR * fi_s))
    fo = min(len(out), int(SR * fo_s))
    if fi > 1:
        out[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    if fo > 1:
        out[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
    return out


def mix_master(
    scene_tracks: list[dict],
    sfx_events: list[tuple[float, str]],
    total_dur: float,
    out_wav: Path,
    cfg: dict,
    cache_dir: Path,
    is_silent_tts: bool = False,
) -> dict:
    """Mix narration + SFX + optional music (or warm preview bed in silent mode) and master to target LUFS."""
    audio_cfg = cfg.get("audio", {})
    target_i = float(audio_cfg.get("target_lufs", -16.0))
    target_tp = -1.5
    target_lra = 11.0

    total_n = max(SR, int(round(total_dur * SR)))
    mix = np.zeros((total_n, 2), dtype=np.float32)

    # Background music (or calm editorial felt pad when using silent placeholder TTS)
    music_dir = Path(audio_cfg.get("music_dir", "assets/music"))
    bgm = _load_bgm(music_dir, total_n, float(audio_cfg.get("music_gain_db", -24)))
    if bgm is not None:
        mix += bgm
    elif is_silent_tts:
        mix += ambient_bed(total_dur) * 0.65

    # Narration
    for tr in scene_tracks:
        p = Path(tr["path"])
        if not p.exists():
            raise ValueError("missing narration track")
        start_i = int(round(float(tr["start"]) * SR))
        mono = _fade_edges(_read_wav_mono(p))
        end_i = min(total_n, start_i + len(mono))
        if end_i > start_i:
            seg = mono[: end_i - start_i]
            mix[start_i:end_i, 0] += seg
            mix[start_i:end_i, 1] += seg

    # SFX
    sfx_gain = 0.52 if is_silent_tts else 0.36
    for ts, name in sfx_events:
        start_i = int(round(float(ts) * SR))
        if start_i < 0 or start_i >= total_n:
            continue
        sig = cached_sfx(name, cache_dir) * sfx_gain
        end_i = min(total_n, start_i + len(sig))
        if end_i > start_i:
            seg = sig[: end_i - start_i]
            mix[start_i:end_i, 0] += seg
            mix[start_i:end_i, 1] += seg

    # Smooth tail fade-out so ending never clips mid-waveform
    fo = min(total_n, int(SR * 0.32))
    mix[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]

    # Soft limiter pre-master to avoid digital clipping
    peak = float(np.max(np.abs(mix)))
    if peak > 0.95:
        mix *= 0.92 / peak

    raw_wav = out_wav.with_suffix(".pre.wav")
    _write_wav_stereo(raw_wav, mix)

    # Pass 1: measure
    p1 = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-i", str(raw_wav),
            "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stats = _parse_loudnorm_json(p1.stderr)
    in_i = stats.get("input_i", "-inf")

    if in_i in ("-inf", "inf", "nan"):
        # Pure silence guard
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        raw_wav.replace(out_wav)
        return {"path": str(out_wav), "input_i": in_i, "target_lufs": target_i, "normalized": False}

    # Pass 2: linear loudnorm
    ln = (
        f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}"
        f":measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}"
        f":measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}"
        f":offset={stats['target_offset']}:linear=true:print_format=summary"
    )
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw_wav),
            "-af", f"{ln},afade=t=out:st={max(0.0, total_dur - 0.30):.3f}:d=0.30",
            "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True,
    )
    raw_wav.unlink(missing_ok=True)
    return {
        "path": str(out_wav),
        "measured_pre_lufs": float(stats["input_i"]),
        "target_lufs": target_i,
        "normalized": True,
    }
