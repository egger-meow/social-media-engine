"""Creative Mode bridge for HeyGen HyperFrames (HTML/CSS/GSAP -> Chromium -> FFmpeg MP4)."""
from __future__ import annotations

import os
import re
from html import escape
import shutil
from .. import config
from .text import plain
import subprocess
from pathlib import Path

from ..policy import assert_no_meta_browser


def _cli():
    local = config.ROOT / ".cache/hf/node_modules/hyperframes/bin/hyperframes.mjs"
    if local.is_file():
        return ["node", str(local)]
    executable = shutil.which("hyperframes")
    return [executable] if executable else []


def compose_kinetic(ep, html, subtitles=True):
    values = {"h1": plain(ep["hook"]["text"]), "aside": ep["sentence"], "p": ep["hint"],
              "footer": ep["closing"]}
    for tag, text in values.items():
        html, n = re.subn(f"(<{tag}>)[^<]*", lambda m: m[1] + escape(text), html)
        if n != 1:
            raise ValueError("invalid kinetic composition")
    duration = float(ep["duration_s"])
    voice = ep.get("voice", {}).get("full", "")
    show = voice.get("show", voice.get("say", "")) if isinstance(voice, dict) else voice
    if subtitles and show:
        html = html.replace("</main>", f"<div class=\"subtitle\">{escape(show)}</div></main>")
    return (html.replace('data-duration="8"', f'data-duration="{duration}"')
            .replace("progress 8s", f"progress {duration}s"))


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
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        assert proc.stdin is not None
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=os.getenv("SME_BROWSER_CHANNEL") or None)
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1, offline=True, service_workers="block")
            page.goto(url, wait_until="networkidle")
            page.wait_for_function("typeof window.__seek === 'function'", timeout=3000)
            for i in range(total_frames):
                t = i / fps
                page.evaluate(f"if (window.__seek) window.__seek({t:.4f});")
                proc.stdin.write(page.screenshot(type="png"))
            browser.close()
    if proc.returncode:
        raise RuntimeError("FFmpeg encoding failed in HyperFrames Chromium fallback")


def render_hyperframes(ep: dict, out_dir: Path, cfg: dict, audio_wav: Path | None = None, *, subtitles=True) -> Path:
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

    if project_dir.name == "paperbond-kinetic":
        project_dir = out_dir / "composition"
        project_dir.mkdir(exist_ok=True)
        html = compose_kinetic(ep, index_html.read_text("utf-8"), subtitles)
        index_html = project_dir / "index.html"
        index_html.write_text(html, "utf-8")

    cli = _cli()
    if cli:
        safe = {"PATH", "HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR", "SYSTEMROOT", "WINDIR",
                "PATHEXT", "LOCALAPPDATA", "APPDATA", "LANG", "HYPERFRAMES_CHROME_PATH", "CHROME_PATH"}
        env = {k: v for k, v in os.environ.items() if k.upper() in safe}
        env["HYPERFRAMES_NO_TELEMETRY"] = "1"
        raw_mp4 = out_dir / "hf_raw.mp4"
        for step, flags in [("check", []), ("render", ["--fps", str(fps), "--output", str(raw_mp4.resolve())])]:
            log = out_dir / f"hf_{step}.log"
            with log.open("wb") as stream:
                proc = subprocess.run([*cli, step, str(project_dir.resolve()), *flags],
                                      stdout=stream, stderr=subprocess.STDOUT, timeout=900, env=env)
            if proc.returncode or "outside_safe_zone" in log.read_text("utf-8", errors="replace"):
                raise ValueError(f"HyperFrames {step} failed, inspect {log.name}")
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw_mp4)]
        if audio_wav and audio_wav.exists():
            cmd += ["-i", str(audio_wav), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
        cmd += [
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps},tpad=stop_mode=clone:stop_duration={duration_s}", "-t", str(duration_s),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-crf", str(rc.get("crf", 18)), "-preset", str(rc.get("preset", "medium")),
            "-movflags", "+faststart", "-shortest", str(final_mp4),
        ]
        subprocess.run(cmd, check=True)
        raw_mp4.unlink(missing_ok=True)
        return final_mp4

    _render_via_playwright(index_html, final_mp4, width, height, fps, duration_s, audio_wav)
    return final_mp4
