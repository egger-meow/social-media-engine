"""Configurable TTS with content-hash caching: Cartesia API, custom CLI command, or offline silent placeholder."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import wave
from pathlib import Path

import numpy as np
import requests

from ..locks import exclusive

SR = 48000


def estimate_duration_s(text: str) -> float:
    """Estimate calm Taiwanese Mandarin + English narration duration."""
    if not text or not text.strip():
        return 1.2
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    eng = len(re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?", text))
    pauses = len(re.findall(r"[，。！？；,.!?;]", text))
    est = cjk / 4.2 + eng / 2.4 + pauses * 0.14
    return max(1.4, round(est, 2))


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    return frames / max(rate, 1)


def _write_silence_wav(path: Path, dur_s: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = max(1, int(round(dur_s * SR)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(np.zeros(n, dtype=np.int16).tobytes())


def _resample_48k_mono(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(dst)]
    subprocess.run(cmd, check=True)


def effective_tts(cfg):
    settings = dict(cfg.get("tts", {}))
    if settings.get("provider") == "cartesia":
        voice = dict(settings.get("cartesia", {}))
        voice["voice_id"] = voice.get("voice_id") or os.getenv("CARTESIA_VOICE_ID", "")
        settings["cartesia"] = voice
    return settings


def _tts_key(text: str, tts_cfg: dict) -> str:
    provider = tts_cfg.get("provider", "silent")
    payload = {
        "provider": provider,
        "text": text.strip(),
        "cartesia": tts_cfg.get("cartesia", {}) if provider == "cartesia" else {},
        "custom_cmd": tts_cfg.get("custom_cmd", {}) if provider == "custom_cmd" else {},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


def synthesize(text: str, cfg: dict, cache_dir: Path) -> dict:
    """Synthesize text to a 48kHz mono PCM WAV, cached by content hash."""
    tts_cfg = effective_tts(cfg)
    with exclusive(cache_dir / "tts" / (_tts_key(text, tts_cfg) + ".lock")):
        return _cached(text, tts_cfg, cache_dir)


def _cached(text, tts_cfg, cache_dir):
    provider = tts_cfg.get("provider", "silent")
    digest = _tts_key(text, tts_cfg)
    tdir = cache_dir / "tts"
    tdir.mkdir(parents=True, exist_ok=True)
    out_wav = tdir / f"{digest}.wav"
    meta_path = tdir / f"{digest}.json"

    if out_wav.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
            if (isinstance(meta, dict) and meta.get("hash") == digest
                    and meta.get("provider") == provider
                    and meta.get("synthetic_silence") is (provider == "silent" or not text.strip())
                    and meta.get("sha256") == hashlib.sha256(out_wav.read_bytes()).hexdigest()
                    and meta.get("duration") == round(wav_duration(out_wav), 3)):
                return {**meta, "cached": True, "path": str(out_wav)}
        except (ValueError, EOFError, wave.Error):
            pass
        meta_path.unlink(missing_ok=True)

    synthetic_silence = False
    if provider == "silent" or not text.strip():
        dur = estimate_duration_s(text)
        _write_silence_wav(out_wav, dur)
        synthetic_silence = True
    elif provider == "cartesia":
        api_key = os.environ.get("CARTESIA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("CARTESIA_API_KEY environment variable is required when tts.provider='cartesia'")
        cc = tts_cfg.get("cartesia", {})
        voice_id = (cc.get("voice_id") or os.environ.get("CARTESIA_VOICE_ID", "")).strip()
        if not voice_id:
            raise RuntimeError("cartesia.voice_id (or CARTESIA_VOICE_ID) is required")
        body = {
            "model_id": cc.get("model_id", "sonic-2"),
            "transcript": text,
            "voice": {"mode": "id", "id": voice_id},
            "language": cc.get("language", "zh"),
            "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 44100},
        }
        headers = {
            "X-API-Key": api_key,
            "Cartesia-Version": "2024-06-10",
            "Content-Type": "application/json",
        }
        resp = requests.post("https://api.cartesia.ai/tts/bytes", headers=headers, json=body, timeout=60, allow_redirects=False)
        resp.raise_for_status()
        tmp_wav = tdir / f"{digest}.raw.wav"
        tmp_wav.write_bytes(resp.content)
        _resample_48k_mono(tmp_wav, out_wav)
        tmp_wav.unlink(missing_ok=True)
        dur = wav_duration(out_wav)
    elif provider == "custom_cmd":
        tpl = (tts_cfg.get("custom_cmd") or {}).get("template", "").strip()
        if not tpl:
            raise RuntimeError("tts.custom_cmd.template is required when tts.provider='custom_cmd'")
        txt_file = tdir / f"{digest}.txt"
        raw_wav = tdir / f"{digest}.raw.wav"
        txt_file.write_text(text, "utf-8")
        raw_wav.unlink(missing_ok=True)
        command = [s.format(text_file=str(txt_file), out_wav=str(raw_wav)) for s in shlex.split(tpl)]
        subprocess.run(command, check=True, timeout=180, stdout=subprocess.DEVNULL)
        _resample_48k_mono(raw_wav, out_wav)
        raw_wav.unlink(missing_ok=True)
        txt_file.unlink(missing_ok=True)
        dur = wav_duration(out_wav)
    else:
        raise ValueError(f"unsupported TTS provider: {provider}")

    meta = {
        "path": str(out_wav),
        "duration": round(dur, 3),
        "provider": provider,
        "hash": digest,
        "sha256": hashlib.sha256(out_wav.read_bytes()).hexdigest(),
        "synthetic_silence": synthetic_silence,
        "cached": False,
    }
    tmp = meta_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(meta_path)
    return meta
