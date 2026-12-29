"""Authorized product demo screen capture using Playwright (strict host allowlist, never Meta!)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from urllib.parse import urlparse

from ..policy import PolicyViolation, assert_no_meta_browser

ALLOWED_DEMO_HOSTS = frozenset({"paperbond.jjmowlab.com", "localhost", "127.0.0.1"})


def capture_demo(url: str, out_mp4: Path, duration_s: float = 6.0, fps: int = 30) -> Path:
    """Capture a calm mobile-framed scroll preview of an authorized PaperBond URL."""
    assert_no_meta_browser(url)
    host = (urlparse(url).hostname or "").lower()
    if host not in ALLOWED_DEMO_HOSTS:
        raise PolicyViolation(f"demo capture host '{host}' not in allowlist {sorted(ALLOWED_DEMO_HOSTS)}")

    from playwright.sync_api import sync_playwright  # type: ignore

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_dir = out_mp4.parent / ".pw_video"
    raw_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(
            service_workers="block",
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            record_video_dir=str(raw_dir),
            record_video_size={"width": 780, "height": 1688},
        )
        def allow_product(route):
            url = urlparse(route.request.url)
            if url.scheme in ("https", "http") and url.hostname in ALLOWED_DEMO_HOSTS:
                route.continue_()
            else:
                route.abort()
        ctx.route("**/*", allow_product)
        page = ctx.new_page()
        page.goto(url, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(800)
        steps = max(6, int(duration_s * 2))
        scroll_h = page.evaluate("() => Math.max(0, document.body.scrollHeight - window.innerHeight)")
        for i in range(steps):
            y = int(scroll_h * min(1.0, (i / max(1, steps - 1)) * 0.72))
            page.evaluate(f"window.scrollTo({{top: {y}, behavior: 'smooth'}})")
            page.wait_for_timeout(int(duration_s * 1000 / steps))
        video = page.video
        ctx.close()
        video_path = video.path() if video else None
        browser.close()

    if not video_path or not Path(video_path).exists():
        raise RuntimeError("Playwright did not produce a demo video file")

    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video_path), "-t", f"{duration_s:.2f}",
            "-r", str(fps), "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-an", "-movflags", "+faststart", str(out_mp4),
        ],
        check=True,
    )
    return out_mp4
