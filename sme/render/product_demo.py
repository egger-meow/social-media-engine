"""Capture public PaperBond pages without an authenticated browser or redirects."""
import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from ..policy import PolicyViolation, assert_no_meta_browser

ALLOWED_DEMO_HOSTS = frozenset({"paperbond.jjmowlab.com", "localhost", "127.0.0.1"})
REVIEWER_DEMO = "https://paperbond.jjmowlab.com/#reviewer"


def demo_origin(url):
    assert_no_meta_browser(url)
    u = urlparse(url)
    if (u.hostname not in ALLOWED_DEMO_HOSTS or u.scheme not in ("http", "https")
            or u.username is not None or u.query or (u.fragment and url != REVIEWER_DEMO)
            or u.params or "\\" in url
            or u.path not in {"", "/", "/sample", "/checkup"}
            or (u.hostname == "paperbond.jjmowlab.com" and
                (u.scheme != "https" or u.netloc != u.hostname))):
        raise PolicyViolation("only the public home, sample and checkup routes are allowed")
    return u.scheme, u.netloc


def capture_demo(url: str, out_mp4: Path, duration_s: float = 6.0, fps: int = 30) -> Path:
    origin = demo_origin(url)
    reviewer = url == REVIEWER_DEMO
    page_url = url.split("#")[0]
    if not 2 <= duration_s <= 15 or out_mp4.suffix.lower() != ".mp4":
        raise ValueError("demo requires 2–15 seconds and an mp4 destination")
    from playwright.sync_api import sync_playwright

    def allow_product(route):
        req = route.request
        target = urlparse(req.url)
        if ((target.scheme, target.netloc) != origin or req.method != "GET"
                or (req.is_navigation_request() and req.url.rstrip("/") != page_url.rstrip("/"))):
            return route.abort()
        response = route.fetch(max_redirects=0, timeout=15000)
        if 300 <= response.status < 400:
            return route.abort()
        route.fulfill(response=response)

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("SME_BROWSER_CHANNEL") or None)
        ctx = browser.new_context(service_workers="block", viewport={"width": 390, "height": 844},
                                  device_scale_factor=2, reduced_motion="reduce")
        ctx.route("**/*", allow_product)
        page = ctx.new_page()
        response = page.goto(page_url, wait_until="networkidle", timeout=30000)
        if not response or not response.ok or page.url.rstrip("/") != page_url.rstrip("/"):
            raise PolicyViolation("demo navigation failed")
        page.wait_for_function("document.body.innerText.length > 80", timeout=10000)
        page.evaluate("document.fonts.ready")
        if reviewer:
            block = page.locator("#reviewer .reviewer-example")
            if "合成範例" not in block.inner_text(timeout=5000):
                raise PolicyViolation("expected the public synthetic example")
            start, height = block.evaluate("""el => {
                const rect = el.getBoundingClientRect();
                return [scrollY + rect.top - 180, Math.max(0, rect.height - innerHeight + 260)];
            }""")
        else:
            start = 0
            height = page.evaluate("Math.min(620, document.body.scrollHeight - innerHeight)")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", "15",
               "-i", "-", "-r", str(fps), "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-an", "-movflags", "+faststart", str(out_mp4)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            count = round(duration_s * 15)
            for i in range(count):
                t = min(1, max(0, (i / (count - 1) - .16) / .7))
                page.evaluate("y => scrollTo({top:y,behavior:'instant'})", start + height * t*t*(3-2*t))
                proc.stdin.write(page.screenshot(type="jpeg", quality=94))
        browser.close()
        if proc.returncode:
            raise RuntimeError("demo encoding failed")
    return out_mp4
