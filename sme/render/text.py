"""Fonts, rich text layout and drawing primitives for the PaperBond motion system.

Rich text markup (kept tiny so Grokbot can write it inline):
  ==text==   marker highlight (sun yellow swipe, animatable)
  **text**   accent colour (brick red) — use for the answer / key word
  __text__   action colour (deep green)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from ..config import load_brand

_MARK = re.compile(r"(==.+?==|\*\*.+?\*\*|__.+?__)")


def hex_rgb(h: str, a: int = 255) -> tuple[int, int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


class Brand:
    """Resolved brand tokens for renderers."""

    def __init__(self, brand_id: str = "paperbond"):
        self.raw = load_brand(brand_id)
        self.c = {k: hex_rgb(v) for k, v in self.raw["palette"].items()}
        self.files = self.raw["fonts"]["files"]
        self.idx = self.raw["fonts"]["ttc_index_tc"]
        self.safe = self.raw["safe_zone"]

    def font(self, kind: str, size: int) -> ImageFont.FreeTypeFont:
        return _font(self.files[kind], self.idx["serif" if kind.startswith("serif") else "sans"],
                     int(size), 700 if kind.endswith("bold") else 400)


@lru_cache(maxsize=256)
def _font(path: str, index: int, size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(path, size, index=index, layout_engine=ImageFont.Layout.BASIC)
    if path.endswith("TC-VF.ttf"):
        font.set_variation_by_axes([weight])
    return font


@dataclass
class Run:
    text: str
    style: str = ""  # "", "mark", "accent", "action"


def parse_rich(s: str) -> list[Run]:
    runs: list[Run] = []
    for part in _MARK.split(s):
        if not part:
            continue
        if part.startswith("==") and part.endswith("=="):
            runs.append(Run(part[2:-2], "mark"))
        elif part.startswith("**") and part.endswith("**"):
            runs.append(Run(part[2:-2], "accent"))
        elif part.startswith("__") and part.endswith("__"):
            runs.append(Run(part[2:-2], "action"))
        else:
            runs.append(Run(part, ""))
    return runs


def plain(s: str) -> str:
    return "".join(r.text for r in parse_rich(s))


def _tokens(text: str) -> list[str]:
    """Break into wrap units: CJK chars individually, latin words with trailing space."""
    return re.findall(r"[A-Za-z0-9'’\-\.,!?;:%$()/]+\s*|\s+|.", text)


_NO_LINE_START = set("，。、！？；：」』）》,.!?;:)%")


@dataclass
class Glyph:
    text: str
    style: str
    x: float
    w: float


@dataclass
class Line:
    glyphs: list[Glyph] = field(default_factory=list)
    width: float = 0.0


def layout(rich: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[Line]:
    lines: list[Line] = []
    for para in rich.split("\n"):
        cur = Line()
        for run in parse_rich(para):
            for tok in _tokens(run.text):
                w = font.getlength(tok)
                if cur.glyphs and cur.width + w > max_w and not tok.isspace():
                    if tok[0] in _NO_LINE_START:  # keep punctuation attached (kinsoku)
                        pass
                    else:
                        _trim(cur, font)
                        lines.append(cur)
                        cur = Line()
                if not cur.glyphs and tok.isspace():
                    continue
                cur.glyphs.append(Glyph(tok, run.style, cur.width, w))
                cur.width += w
        _trim(cur, font)
        lines.append(cur)
    return lines


def _trim(line: Line, font) -> None:
    if line.glyphs and line.glyphs[-1].text.endswith(" "):
        g = line.glyphs[-1]
        g.text = g.text.rstrip()
        g.w = font.getlength(g.text)
        line.width = g.x + g.w


@dataclass
class TextBlock:
    image: Image.Image
    marks: list[tuple[int, int, int, int]]  # highlight rects (x0,y0,x1,y1) in block coords
    lines: int


def render_text(
    brand: Brand,
    rich: str,
    kind: str,
    size: int,
    max_w: float,
    color: str = "ink",
    align: str = "left",
    leading: float = 1.42,
    tracking_px: float = 0.0,
) -> TextBlock:
    """Render rich text to a transparent RGBA block. Highlights are returned separately so
    templates can animate the marker swipe underneath the text."""
    font = brand.font(kind, size)
    lines = layout(rich, font, max_w)
    lh = int(size * leading)
    width = int(max((ln.width for ln in lines), default=1)) + 8
    if align != "left":
        width = int(max_w)
    asc, desc = font.getmetrics()
    height = lh * len(lines) + max(0, desc) + 12
    img = Image.new("RGBA", (max(width, 1), max(height, 1)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    marks: list[tuple[int, int, int, int]] = []
    style_color = {"": brand.c[color], "mark": brand.c[color], "accent": brand.c["accent"], "action": brand.c["action"]}
    for i, ln in enumerate(lines):
        ox = 0 if align == "left" else ((width - ln.width) / 2 if align == "center" else width - ln.width)
        y = i * lh + (lh - size) // 2 - int(size * 0.08)
        line_marks: list[tuple[int, int, int, int]] = []
        for g in ln.glyphs:
            if g.style == "mark":
                rect = (int(ox + g.x - 6), int(y + size * 0.52), int(ox + g.x + g.w + 6), int(y + size * 1.08))
                if line_marks and rect[0] <= line_marks[-1][2] + 16:
                    prev = line_marks[-1]
                    line_marks[-1] = (prev[0], min(prev[1], rect[1]), max(prev[2], rect[2]), max(prev[3], rect[3]))
                else:
                    line_marks.append(rect)
            d.text((ox + g.x, y), g.text, font=font, fill=style_color[g.style])
        marks.extend(line_marks)
    return TextBlock(img, marks, len(lines))


def rounded_card(w: int, h: int, fill, radius: int = 28, shadow: bool = True, border=None) -> Image.Image:
    """Paper card with the site's soft 'paper depth' shadow."""
    pad = 60 if shadow else 0
    img = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    if shadow:
        from PIL import ImageFilter

        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 22, pad + w, pad + h + 18), radius, fill=(17, 47, 41, 60))
        sh = sh.filter(ImageFilter.GaussianBlur(22))
        img.alpha_composite(sh)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((pad, pad, pad + w, pad + h), radius, fill=fill, outline=border, width=2 if border else 0)
    return img


CARD_PAD = 60  # offset of the card body inside rounded_card() images
