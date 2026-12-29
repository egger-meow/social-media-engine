"""Media spec validation (ffprobe), EBU R128 loudness measurement, clipping and tail checks."""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np


def _parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        return float(num) / max(float(den), 1e-6)
    return float(rate_str)


def probe_video(mp4_path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(mp4_path)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(res.stdout)
    streams = info.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"), None)
    aus = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float((info.get("format") or {}).get("duration") or 0.0)

    issues: list[str] = []
    if not vs:
        issues.append("missing_video_stream")
    if not aus:
        issues.append("missing_audio_stream")

    w = int(vs.get("width", 0)) if vs else 0
    h = int(vs.get("height", 0)) if vs else 0
    fps = _parse_fps(str(vs.get("r_frame_rate", "0"))) if vs else 0.0
    vcodec = vs.get("codec_name", "") if vs else ""
    pix = vs.get("pix_fmt", "") if vs else ""
    acodec = aus.get("codec_name", "") if aus else ""
    sr = int(aus.get("sample_rate", 0)) if aus else 0

    if (w, h) != (1080, 1920):
        issues.append(f"resolution={w}x{h} (expected 1080x1920)")
    if not (29.5 <= fps <= 30.5):
        issues.append(f"fps={fps:.2f} (expected 30)")
    if vcodec != "h264":
        issues.append(f"vcodec={vcodec} (expected h264)")
    if pix != "yuv420p":
        issues.append(f"pix_fmt={pix} (expected yuv420p)")
    if acodec != "aac":
        issues.append(f"acodec={acodec} (expected aac)")
    if sr != 48000:
        issues.append(f"sample_rate={sr} (expected 48000)")
    if not (8.0 <= dur <= 90.0):
        issues.append(f"duration={dur:.2f}s (expected 8-90s)")

    return {
        "passed": len(issues) == 0,
        "width": w,
        "height": h,
        "fps": round(fps, 2),
        "vcodec": vcodec,
        "pix_fmt": pix,
        "acodec": acodec,
        "sample_rate": sr,
        "duration_s": round(dur, 2),
        "size_mb": round(mp4_path.stat().st_size / (1024 * 1024), 2),
        "issues": issues,
    }


def measure_audio(mp4_path: Path, target_lufs: float = -16.0, tol: float = 1.0) -> dict:
    p = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(mp4_path),
            "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr, re.S)
    if not m:
        return {"passed": False, "reason": "could_not_parse_loudnorm"}
    stats = json.loads(m.group(0))
    lufs = float(stats["input_i"]) if stats["input_i"] not in ("-inf", "inf") else -99.0
    tp = float(stats["input_tp"]) if stats["input_tp"] not in ("-inf", "inf") else -99.0
    lufs_ok = abs(lufs - target_lufs) <= tol
    clip_ok = tp <= -1.0

    # Tail check: inspect final 0.15s RMS
    tail_cmd = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-sseof", "-0.18", "-i", str(mp4_path),
         "-f", "f32le", "-ac", "1", "-ar", "48000", "-"],
        capture_output=True, check=False,
    )
    tail_arr = np.frombuffer(tail_cmd.stdout, dtype=np.float32) if tail_cmd.stdout else np.zeros(1, dtype=np.float32)
    tail_slice = tail_arr[-int(48000 * 0.15):] if len(tail_arr) > int(48000 * 0.15) else tail_arr
    rms = float(np.sqrt(np.mean(tail_slice ** 2))) if len(tail_slice) else 0.0
    tail_dbfs = 20.0 * math.log10(max(rms, 1e-6))
    tail_ok = tail_cmd.returncode == 0 and len(tail_cmd.stdout) >= 7200 * 4 and tail_dbfs < -30.0

    return {
        "passed": lufs_ok and clip_ok and tail_ok,
        "lufs": round(lufs, 2),
        "target_lufs": target_lufs,
        "lufs_ok": lufs_ok,
        "true_peak_dbtp": round(tp, 2),
        "clip_ok": clip_ok,
        "tail_rms_dbfs": round(tail_dbfs, 1),
        "tail_ok": tail_ok,
    }
