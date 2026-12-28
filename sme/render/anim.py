"""Timing, easing and compositing helpers."""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


@lru_cache(maxsize=16)
def _bezier(p1x: float, p1y: float, p2x: float, p2y: float):
    def bx(t):
        return 3 * (1 - t) ** 2 * t * p1x + 3 * (1 - t) * t * t * p2x + t ** 3

    def by(t):
        return 3 * (1 - t) ** 2 * t * p1y + 3 * (1 - t) * t * t * p2y + t ** 3

    def solve(x):
        lo, hi = 0.0, 1.0
        for _ in range(28):
            mid = (lo + hi) / 2
            if bx(mid) < x:
                lo = mid
            else:
                hi = mid
        return by((lo + hi) / 2)

    return solve


# Site tokens: --ease-lift / --ease-settle
lift = _bezier(0.22, 1.0, 0.36, 1.0)
settle = _bezier(0.16, 1.0, 0.3, 1.0)
inout = _bezier(0.65, 0.0, 0.35, 1.0)


def prog(t: float, start: float, dur: float) -> float:
    """Linear 0..1 progress of an animation starting at `start` lasting `dur` seconds."""
    if dur <= 0:
        return 1.0 if t >= start else 0.0
    return clamp((t - start) / dur)


def back_out(x: float, s: float = 1.4) -> float:
    """Gentle overshoot for stamps/badges only."""
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def lerp(a: float, b: float, x: float) -> float:
    return a + (b - a) * x


_ALPHA_LUT = {}


def _lut(op: float):
    q = int(round(op * 40))
    if q not in _ALPHA_LUT:
        f = q / 40
        _ALPHA_LUT[q] = [int(a * f) for a in range(256)]
    return _ALPHA_LUT[q]


def paste(base: Image.Image, layer: Image.Image, xy, opacity: float = 1.0, scale: float = 1.0) -> None:
    """Alpha-composite `layer` onto RGBA `base` at top-left xy with opacity/scale (center-anchored scale).

    Safely clips regions extending outside `base` bounds.
    """
    if opacity <= 0.01:
        return
    x, y = xy
    if abs(scale - 1.0) > 0.002:
        w, h = layer.size
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        layer = layer.resize((nw, nh), Image.BICUBIC)
        x += (w - nw) / 2
        y += (h - nh) / 2
    ix, iy = int(round(x)), int(round(y))
    bx0 = max(0, ix)
    by0 = max(0, iy)
    bx1 = min(base.width, ix + layer.width)
    by1 = min(base.height, iy + layer.height)
    if bx1 <= bx0 or by1 <= by0:
        return
    if bx0 != ix or by0 != iy or bx1 != ix + layer.width or by1 != iy + layer.height:
        layer = layer.crop((bx0 - ix, by0 - iy, bx1 - ix, by1 - iy))
    if opacity < 0.99:
        layer = layer.copy()
        layer.putalpha(layer.getchannel("A").point(_lut(opacity)))
    base.alpha_composite(layer, (bx0, by0))


def wobble(t: float, amp: float = 2.0, hz: float = 0.35) -> float:
    """Very slow drift so static frames still feel alive (no jitter)."""
    return amp * math.sin(2 * math.pi * hz * t)
