"""Stage = canvas geometry, backgrounds, brand chrome, subtitles and layout auditing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw

from .anim import lift, paste, prog
from .text import Brand, render_text, rounded_card, CARD_PAD


@dataclass
class Scene:
    name: str
    bg: str = "paper"  # paper | dark
    min_dur: float = 2.0
    narration: str = ""  # what TTS says (may use phonetic spellings)
    subtitle: str = ""  # what viewers read (canonical text, also used for ASR comparison)
    setup: Callable | None = None  # setup(stage, scene) -> pre-render layers into scene.cache
    draw: Callable | None = None  # draw(frame, t, dur, stage, scene)
    sfx: list = field(default_factory=list)  # [(local_time, "tick"|"chime"|"whoosh"|"pop")]
    fixed_dur: float | None = None
    show_sub: bool = True
    cache: dict = field(default_factory=dict)


class Stage:
    def __init__(self, brand: Brand, width: int = 1080, height: int = 1920, safe: dict | None = None, subtitles: bool = True):
        self.b = brand
        self.w, self.h = width, height
        s = safe or brand.safe
        self.x0, self.y0 = s["left"], s["top"]
        self.x1, self.y1 = width - s["right"], height - s["bottom"]
        self.content_top = self.y0 + 58
        self.subtitles = subtitles
        self.sub_band = 176 if subtitles else 0
        self.content_bottom = self.y1 - self.sub_band
        self.cw = self.x1 - self.x0
        self.boxes: dict[str, tuple] = {}
        self._bg: dict[str, Image.Image] = {}

    # ------------------------------------------------------------------ backgrounds
    def background(self, kind: str) -> Image.Image:
        if kind not in self._bg:
            self._bg[kind] = self._make_bg(kind)
        return self._bg[kind].copy()

    def _make_bg(self, kind: str) -> Image.Image:
        rng = np.random.default_rng(7)
        if kind == "dark":
            base = np.array(self.b.c["coast"][:3], dtype=np.float32)
            yy, xx = np.mgrid[0 : self.h, 0 : self.w]
            d = np.sqrt(((xx - self.w * 0.5) / self.w) ** 2 + ((yy - self.h * 0.42) / self.h) ** 2)
            vign = (1.0 - np.clip(d * 0.9, 0, 0.55))[..., None]
            img = base[None, None, :] * (0.78 + 0.32 * vign)
            img += rng.normal(0, 3.2, (self.h, self.w, 1))
        else:
            base = np.array(self.b.c["canvas"][:3], dtype=np.float32)
            img = np.ones((self.h, self.w, 3), np.float32) * base
            img += rng.normal(0, 2.6, (self.h, self.w, 1))  # paper grain
            # soft fibre streaks
            streak = rng.normal(0, 1.0, (self.h, 1, 1)) * 1.4
            img += streak
        arr = np.clip(img, 0, 255).astype(np.uint8)
        im = Image.fromarray(arr, "RGB").convert("RGBA")
        if kind != "dark":
            d = ImageDraw.Draw(im)
            rule = self.b.c["rule"][:3] + (70,)
            for y in range(self.y0 + 40, self.y1, 72):  # faint notebook rules
                d.line((0, y, self.w, y), fill=rule, width=1)
            d.line((self.x0 - 30, 0, self.x0 - 30, self.h), fill=self.b.c["accent"][:3] + (38,), width=2)
        return im

    def is_dark(self, kind: str) -> bool:
        return kind == "dark"

    # ------------------------------------------------------------------ placement + audit
    def place(self, frame, layer, xy, opacity=1.0, scale=1.0, tag: str | None = None) -> None:
        paste(frame, layer, xy, opacity, scale)
        if tag and opacity > 0.9 and abs(scale - 1) < 0.05:
            x, y = xy
            box = (int(x), int(y), int(x + layer.width), int(y + layer.height))
            self.boxes[tag] = box

    def place_card(self, frame, card, xy, opacity=1.0, scale=1.0, tag=None):
        """Cards carry a shadow margin; audit the card body only."""
        x, y = xy
        paste(frame, card, (x - CARD_PAD, y - CARD_PAD), opacity, scale)
        if tag and opacity > 0.9 and abs(scale - 1) < 0.05:
            self.boxes[tag] = (int(x), int(y), int(x + card.width - 2 * CARD_PAD), int(y + card.height - 2 * CARD_PAD))

    def audit(self) -> list[dict]:
        bad = []
        sub_box = self.boxes.get("subtitle")
        for tag, (a, b, c, d) in self.boxes.items():
            if tag.startswith(("deco:", "chrome:")):
                continue
            if a < self.x0 - 2 or b < self.y0 - 2 or c > self.x1 + 2 or d > self.y1 + 2:
                bad.append({"tag": tag, "reason": "outside_safe_zone", "box": [a, b, c, d], "safe": [self.x0, self.y0, self.x1, self.y1]})
            elif tag != "subtitle" and self.subtitles and sub_box and d > self.content_bottom + 8:
                # Content crossed into the subtitle band when a subtitle is active on the scene
                bad.append({"tag": tag, "reason": "overlaps_subtitle_band", "box": [a, b, c, d], "content_bottom": self.content_bottom})
        return bad

    # ------------------------------------------------------------------ chrome
    def chrome(self, frame, scene_bg: str, gt: float, total: float, cache: dict) -> None:
        dark = scene_bg == "dark"
        key = f"wm_{dark}"
        if key not in cache:
            cache[key] = render_text(self.b, "紙屬英文  PaperBond", "serif_bold", 30, 600, color="page" if dark else "muted")
        wm = cache[key].image
        paste(frame, wm, (self.x0, self.y0 - 6), 0.85)
        self.boxes.setdefault("chrome:wordmark", (self.x0, self.y0 - 6, self.x0 + wm.width, self.y0 - 6 + wm.height))
        # progress hairline (decorative, lives above safe area on purpose)
        p = min(1.0, gt / max(total, 0.01))
        d = ImageDraw.Draw(frame)
        y = self.y0 - 34
        track = (self.b.c["page"][:3] + (50,)) if dark else (self.b.c["rule"][:3] + (180,))
        d.rounded_rectangle((self.x0, y, self.x1, y + 6), 3, fill=track)
        d.rounded_rectangle((self.x0, y, self.x0 + max(6, int(self.cw * p)), y + 6), 3, fill=self.b.c["sun"] if dark else self.b.c["action"])

    # ------------------------------------------------------------------ subtitles
    def draw_subtitle(self, frame, text: str, dark: bool, opacity: float, cache: dict) -> None:
        if not text or not self.subtitles:
            return
        key = ("sub", text, dark)
        if key not in cache:
            sz = 36
            tb = render_text(self.b, text, "sans_bold", sz, self.cw - 64, color="page" if dark else "ink", align="center", leading=1.28)
            while (tb.lines > 1 and sz > 28) or (tb.image.width > self.cw - 56 and sz > 28):
                sz -= 2
                tb = render_text(self.b, text, "sans_bold", sz, self.cw - 64, color="page" if dark else "ink", align="center", leading=1.28)
            chip = Image.new("RGBA", (self.cw, tb.image.height + 26), (0, 0, 0, 0))
            fill = (4, 30, 32, 168) if dark else self.b.c["paper"][:3] + (235,)
            border = (self.b.c["sun"][:3] + (70,)) if dark else self.b.c["rule"]
            ImageDraw.Draw(chip).rounded_rectangle((0, 0, chip.width - 1, chip.height - 1), 22, fill=fill, outline=border, width=2)
            chip.alpha_composite(tb.image, ((chip.width - tb.image.width) // 2, 13))
            cache[key] = chip
        chip = cache[key]
        y = self.y1 - chip.height - 8
        self.place(frame, chip, (self.x0, y), opacity, tag="subtitle")


def split_subtitle(text: str, max_chars: int = 21) -> list[str]:
    """Split canonical subtitle text into readable chunks on punctuation or word boundaries."""
    parts = [p.strip() for p in re.split(r"(?<=[，。！？；、,.!?;])\s*|\n", text) if p and p.strip()]
    out: list[str] = []
    for p in parts:
        # Measure visual width roughly (CJK ~ 1.0, ASCII ~ 0.55)
        def vis_len(s: str) -> float:
            return sum(0.55 if ord(ch) < 128 else 1.0 for ch in s)

        while vis_len(p) > max_chars:
            # Prefer breaking at a space or arrow/punctuation near the limit
            cut = -1
            acc = 0.0
            for idx, ch in enumerate(p):
                acc += 0.55 if ord(ch) < 128 else 1.0
                if ch in (" ", "→", "·", "：") and acc >= max_chars * 0.45:
                    cut = idx + 1
                if acc >= max_chars:
                    if cut == -1:
                        # Avoid splitting inside an ASCII word
                        if ord(ch) < 128 and ch.isalpha():
                            j = idx
                            while j > 0 and p[j - 1].isalpha():
                                j -= 1
                            cut = j if j > 0 else idx
                        else:
                            cut = idx
                    break
            if cut <= 0 or cut >= len(p):
                break
            chunk = p[:cut].strip()
            if chunk:
                out.append(chunk)
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out


def subtitle_at(chunks: list[str], t: float, start: float, length: float) -> tuple[str, float]:
    """Return (chunk, opacity) to show at local time t for narration spanning [start, start+length]."""
    if not chunks or t < start - 0.05:
        return "", 0.0
    total = sum(max(len(c), 2) for c in chunks)
    acc = start
    for c in chunks:
        seg = length * max(len(c), 2) / total
        if t < acc + seg or c is chunks[-1]:
            op = min(1.0, prog(t, acc - 0.05, 0.12) * 1.0)
            return c, op
        acc += seg
    return "", 0.0


__all__ = ["Scene", "Stage", "split_subtitle", "subtitle_at", "rounded_card", "lift"]
