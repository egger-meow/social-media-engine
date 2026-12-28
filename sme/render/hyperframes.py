"""Creative Mode bridge for HeyGen HyperFrames (HTML/CSS/GSAP -> Chromium -> FFmpeg MP4)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ..policy import assert_no_meta_browser


def _has_hyperframes_cli() -> bool:
    if not shutil.which("npx"):
        return False
    res = subprocess.run(
        ["npx", "--no-install", "hyperframes", "--version"],
        capture_output=True, text=True, check=False,
    )
    return res.returncode == 0


def _render_via_playwright(index_html: Path, out_mp4: Path, width: int, height: int, fps: int, duration_s: float, audio_wav: Path | None) -> None:
    """Deterministic fallback: step window.__seek(t) in headless Chromium and pipe PNG frames to FFmpeg."""
    from playwright.sync_api import sync_playwright  # type: ignore

    url = index_html.resolve().as_uri()
    assert_no_meta_browser(url)
    total_frames = int(round(duration_s * fps))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "image2pipe", "-vcodec", "png", "-r", str(fps), "-i", "-",
    ]
    if audio_wav and audio_wav.exists():
        cmd += ["-i", str(audio_wav), "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-c:a", "aac", "-b:a", "160k", "-shortest"]
    cmd += [
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-crf", "18", "-preset", "medium", "-movflags", "+faststart", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(url, wait_until="networkidle")
        for i in range(total_frames):
            t = i / fps
            page.evaluate(f"if (window.__seek) window.__seek({t:.4f});")
            proc.stdin.write(page.screenshot(type="png"))
        browser.close()
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("FFmpeg encoding failed in HyperFrames Chromium fallback")


def render_hyperframes(ep: dict, out_dir: Path, cfg: dict, audio_wav: Path | None = None) -> Path:
    project_dir = Path(ep["project_dir"]).resolve()
    index_html = project_dir / "index.html"
    if not index_html.exists():
        raise FileNotFoundError(f"HyperFrames composition not found: {index_html}")

    rc = cfg.get("render", {})
    width = int(rc.get("width", 1080))
    height = int(rc.get("height", 1920))
    fps = int(rc.get("fps", 30))
    duration_s = float(ep.get("duration_s", 15.0))
    out_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = out_dir / "video.mp4"

    if _has_hyperframes_cli():
        subprocess.run(["npx", "hyperframes", "check", str(project_dir)], check=True)
        raw_mp4 = out_dir / "hf_raw.mp4"
        subprocess.run(
            ["npx", "hyperframes", "render", str(project_dir), "--output", str(raw_mp4)],
            check=True,
        )
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw_mp4)]
        if audio_wav and audio_wav.exists():
            cmd += ["-i", str(audio_wav), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
        cmd += [
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-crf", str(rc.get("crf", 18)), "-preset", str(rc.get("preset", "medium")),
            "-movflags", "+faststart", "-shortest", str(final_mp4),
        ]
        subprocess.run(cmd, check=True)
        raw_mp4.unlink(missing_ok=True)
        return final_mp4

    _render_via_playwright(index_html, final_mp4, width, height, fps, duration_s, audio_wav)
    return final_mp4
