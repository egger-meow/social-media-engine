"""Reusable animated building blocks shared by templates."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

from .anim import back_out, clamp, inout, lift, paste, prog, settle, wobble
from .stage import Scene, Stage
from .text import CARD_PAD, Brand, plain, render_text, rounded_card


# ---------------------------------------------------------------- sizing
def fit_size(b: Brand, text: str, kind: str, max_w: float, start: int, minimum: int) -> int:
    size = start
    while size > minimum:
        f = b.font(kind, size)
        if all(f.getlength(plain(line)) <= max_w for line in text.split("\n")):
            return size
        size -= 2
    return minimum


# ---------------------------------------------------------------- primitives
def rise(st: Stage, frame, layer, x, y, t, start, dur=0.6, dy=46, tag=None, card=False):
    p = lift(prog(t, start, dur))
    if p <= 0:
        return p
    pos = (x, y + (1 - p) * dy)
    if card:
        st.place_card(frame, layer, pos, opacity=p, tag=tag)
    else:
        st.place(frame, layer, pos, opacity=p, tag=tag)
    return p


def marker(frame, rect, p, color, dark=False, ox=0, oy=0):
    """Highlighter swipe left→right. On dark scenes it becomes a thick underline."""
    if p <= 0:
        return
    x0, y0, x1, y1 = rect
    x0, x1, y0, y1 = x0 + ox, x1 + ox, y0 + oy, y1 + oy
    if dark:
        y0 = y1 - 16
    xe = x0 + (x1 - x0) * clamp(p)
    ov = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle((x0, y0, xe, y1), 8, fill=color[:3] + (235 if not dark else 255,))
    frame.alpha_composite(ov)


def marker_local(frame, rect, p, color, dark, ox, oy):
    """Faster variant: draw into a small region instead of full-frame overlay."""
    if p <= 0:
        return
    x0, y0, x1, y1 = rect
    if dark:
        y_top = y1 + 4
        h = 9
    else:
        y_top = y0
        h = int(y1 - y0)
    w = int(x1 - x0)
    if w <= 0 or h <= 0:
        return
    tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, max(1, int(w * clamp(p))), h - 1), 6, fill=color[:3] + (240 if not dark else 255,))
    paste(frame, tile, (x0 + ox, y_top + oy))


def check_stamp(b: Brand, p: float, size=120, color="success") -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = b.c[color]
    a = clamp(p / 0.6)
    if a > 0:
        d.arc((6, 6, size - 6, size - 6), -90, -90 + 360 * a, fill=col, width=8)
    c = clamp((p - 0.45) / 0.55)
    if c > 0:
        pts = [(size * 0.28, size * 0.52), (size * 0.45, size * 0.68), (size * 0.74, size * 0.36)]
        seg1 = min(1.0, c * 2)
        mid = (pts[0][0] + (pts[1][0] - pts[0][0]) * seg1, pts[0][1] + (pts[1][1] - pts[0][1]) * seg1)
        d.line([pts[0], mid], fill=col, width=10)
        if c > 0.5:
            s2 = (c - 0.5) * 2
            end = (pts[1][0] + (pts[2][0] - pts[1][0]) * s2, pts[1][1] + (pts[2][1] - pts[1][1]) * s2)
            d.line([pts[1], end], fill=col, width=10)
    return img


def red_pen(frame, rect, p_strike, p_circle, b: Brand, ox, oy):
    x0, y0, x1, y1 = rect
    x0, x1, y0, y1 = x0 + ox, x1 + ox, y0 + oy, y1 + oy
    d = ImageDraw.Draw(frame)
    col = b.c["accent"]
    if p_strike > 0:
        ym = (y0 + y1) / 2 - 4
        xe = x0 + (x1 - x0) * clamp(p_strike)
        d.line((x0 + 2, ym + 4, xe - 2, ym - 4), fill=col, width=6)
    if p_circle > 0:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 - 4
        rx, ry = (x1 - x0) / 2 + 10, (y1 - y0) / 2 + 18
        n = int(64 * clamp(p_circle)) + 1
        pts = []
        for i in range(n):
            a = -2.2 + 2 * math.pi * 1.08 * i / 64
            jitter = 1 + 0.028 * math.sin(i * 1.7)
            pts.append((cx + rx * jitter * math.cos(a), cy + ry * jitter * math.sin(a)))
        if len(pts) > 1:
            d.line(pts, fill=col, width=5, joint="curve")


def chip(b: Brand, text: str, fg="action", bg="paper", border="rule", size=34, pad=(26, 12)) -> Image.Image:
    tb = render_text(b, text, "sans_bold", size, 900, color=fg, leading=1.2)
    w, h = tb.image.width + pad[0] * 2, tb.image.height + pad[1] * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=b.c[bg] if bg else None, outline=b.c[border] if border else None, width=2)
    img.alpha_composite(tb.image, (pad[0], pad[1]))
    return img


def ring_timer(b: Brand, remaining: float, total: float, size=96, dark=False) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, size - 4, size - 4), fill=b.c["paper"], outline=b.c["rule"], width=4)
    frac = clamp(remaining / total)
    if frac > 0:
        d.arc((4, 4, size - 4, size - 4), -90, -90 + 360 * frac, fill=b.c["accent"], width=8)
    n = str(max(1, math.ceil(remaining - 1e-6))) if remaining > 0 else "!"
    f = b.font("serif_bold", int(size * 0.46))
    w = f.getlength(n)
    d.text(((size - w) / 2, size * 0.2), n, font=f, fill=b.c["ink"])
    return img


# ---------------------------------------------------------------- scenes
def voice(ep: dict, key: str, default: str = "") -> tuple[str, str]:
    v = (ep.get("voice") or {}).get(key, default)
    if isinstance(v, dict):
        show = v.get("show") or v.get("say", "")
        return v.get("say", show), show
    return v, v


def hook_scene(st: Stage, ep: dict) -> Scene:
    hook = ep["hook"]
    text = hook["text"]
    say, show = voice(ep, "hook", plain(text).replace("\n", ""))
    kicker = hook.get("kicker", "")
    tease = hook.get("tease", "")

    def setup(st, sc):
        b = st.b
        size = fit_size(b, text, "serif_bold", st.cw - 16, 104, 60)
        sc.cache["lines"] = [render_text(b, ln, "serif_bold", size, st.cw - 12, color="page", leading=1.32) for ln in text.split("\n")]
        sc.cache["kicker"] = chip(b, kicker, fg="sun", bg=None, border="sun", size=34) if kicker else None
        sc.cache["tease"] = render_text(b, tease, "sans_regular", 38, st.cw - 12, color="sun") if tease else None
        default_deco = "?" if ep.get("template") == "quiz_challenge" else ("!" if ep.get("template") == "common_mistake" else "Aa")
        sc.cache["deco"] = render_text(b, hook.get("deco", default_deco), "serif_bold", 780, 900, color="sun").image

    def draw(frame, t, dur, st, sc):
        b = st.b
        deco = sc.cache["deco"]
        st.place(frame, deco, (st.x1 - deco.width * 0.62, st.content_top + 320 + wobble(t, 8)), 0.07 * lift(prog(t, 0, 0.8)), tag="deco:q")
        lines = sc.cache["lines"]
        k = sc.cache["kicker"]
        tz = sc.cache["tease"]
        k_block = (k.height + 36) if k else 0
        tz_block = (tz.image.height + 36) if tz else 0
        total_h = k_block + sum(l.image.height for l in lines) + tz_block
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(24, (avail - total_h) * 0.42)
        if k:
            rise(st, frame, k, st.x0, y, t, 0.0, tag="hook:kicker")
            y += k_block
        for i, tb in enumerate(lines):
            start = 0.06 + i * 0.16
            p = lift(prog(t, start, 0.6))
            oy = y + (1 - p) * 52
            for r in tb.marks:
                marker_local(frame, r, inout(prog(t, 0.55 + i * 0.16, 0.5)), b.c["sun"], True, st.x0, oy)
            st.place(frame, tb.image, (st.x0, oy), p, tag=f"hook:line{i}")
            y += tb.image.height
        if tz:
            rise(st, frame, tz.image, st.x0, min(y + 36, st.content_bottom - tz.image.height - 4), t, 0.9, tag="hook:tease")

    return Scene("hook", bg="dark", min_dur=hook.get("min_dur", 2.4), narration=say, subtitle=show, setup=setup, draw=draw,
                 sfx=[(0.0, "whoosh")], show_sub=False)


def cta_scene(st: Stage, ep: dict, brand_raw: dict) -> Scene:
    cta = ep.get("cta") or {}
    prompt = cta.get("comment_prompt", brand_raw["cta"]["comment_prompt_zh"])
    button = cta.get("button", brand_raw["cta"]["primary_zh"])
    tagline = cta.get("tagline", brand_raw["tagline_zh"])
    say, show = voice(ep, "cta", cta.get("say", f"{prompt}。{button}，連結在簡介。"))

    def setup(st, sc):
        b = st.b
        p_size = fit_size(b, prompt, "sans_bold", st.cw - 64, 38, 28)
        sc.cache["prompt"] = chip(b, prompt, fg="ink", bg="marker", border=None, size=p_size, pad=(30, 16))
        sc.cache["mark"] = render_text(b, "紙屬英文", "serif_bold", 128, st.cw, color="ink", align="center")
        sc.cache["en"] = render_text(b, "P A P E R B O N D", "serif_regular", 34, st.cw, color="muted", align="center")
        sc.cache["tag"] = render_text(b, tagline, "sans_regular", 38, st.cw - 40, color="text", align="center")
        btxt = render_text(b, button + "  →", "sans_bold", 44, st.cw - 120, color="page")
        w, h = min(st.cw, btxt.image.width + 96), btxt.image.height + 46
        btn = rounded_card(w, h, b.c["action"], radius=h // 2, shadow=True)
        btn.alpha_composite(btxt.image, (CARD_PAD + (w - btxt.image.width) // 2, CARD_PAD + 23))
        sc.cache["btn"] = btn
        sc.cache["url"] = render_text(b, "paperbond.jjmowlab.com", "sans_regular", 32, st.cw, color="muted", align="center")

    def draw(frame, t, dur, st, sc):
        pr = sc.cache["prompt"]
        btn = sc.cache["btn"]
        btn_h = btn.height - 2 * CARD_PAD
        url = sc.cache["url"].image
        content_h = (
            pr.height
            + sc.cache["mark"].image.height
            + sc.cache["en"].image.height
            + sc.cache["tag"].image.height
            + btn_h
            + url.height
        )
        avail = st.content_bottom - st.content_top
        gaps = [120, 8, 56, 78, 30]
        extra = sum(gaps)
        if content_h + extra > avail - 40:
            scale = max(0.35, (avail - 40 - content_h) / max(extra, 1))
            gaps = [int(g * scale) for g in gaps]
        y = st.content_top + max(16, (avail - (content_h + sum(gaps))) * 0.42)
        rise(st, frame, pr, st.x0 + (st.cw - pr.width) / 2, y, t, 0.0, tag="cta:prompt")
        y += pr.height + gaps[0]
        for key, gap, start in (("mark", gaps[1], 0.15), ("en", gaps[2], 0.25), ("tag", gaps[3], 0.35)):
            img = sc.cache[key].image
            rise(st, frame, img, st.x0, y, t, start, tag=f"cta:{key}")
            y += img.height + gap
        bw = btn.width - 2 * CARD_PAD
        p = back_out(clamp(prog(t, 0.55, 0.5))) if t > 0.55 else 0
        pulse = 1 + 0.018 * math.sin(max(0, t - 1.4) * 3.2) if t > 1.4 else 1
        if p > 0:
            st.place_card(frame, btn, (st.x0 + (st.cw - bw) / 2, y), opacity=clamp(p), scale=(0.9 + 0.1 * p) * pulse if p < 1 else pulse, tag="cta:button")
        y += btn_h + gaps[4]
        rise(st, frame, url, st.x0, y, t, 0.8, tag="cta:url")

    return Scene("cta", bg="paper", min_dur=cta.get("min_dur", 3.2), narration=say, subtitle=show, setup=setup, draw=draw, sfx=[(0.55, "pop")])


def explain_scene(st: Stage, ep: dict, title: str, lines: list[str], example: str = "", key="explain", label="解析") -> Scene:
    say, show = voice(ep, key, plain(title))

    def setup(st, sc):
        b = st.b
        inner = st.cw - 104
        avail = st.content_bottom - st.content_top - 32
        row_size, pad_y, row_gap, title_max = 42, 54, 22, 62
        for _ in range(6):
            lab = chip(b, label, fg="page", bg="action", border=None, size=30)
            tt = render_text(b, title, "serif_bold", fit_size(b, title, "serif_bold", inner, title_max, 40), inner, color="ink", leading=1.32)
            rows = [render_text(b, ln, "sans_regular", row_size, inner - 46, color="text", leading=1.40) for ln in lines]
            ex = render_text(b, example, "serif_regular", max(32, row_size - 2), inner, color="action", leading=1.40) if example else None
            h = pad_y + lab.height + 24 + tt.image.height + 26 + sum(r.image.height + row_gap for r in rows)
            if ex:
                h += 18 + 26 + ex.image.height
            h += pad_y - 12
            if h <= avail or row_size <= 32:
                break
            row_size -= 3
            title_max -= 4
            pad_y = max(36, pad_y - 6)
            row_gap = max(14, row_gap - 3)
        sc.cache["label"] = lab
        sc.cache["title"] = tt
        sc.cache["rows"] = rows
        sc.cache["ex"] = ex
        sc.cache["pad_y"] = pad_y
        sc.cache["row_gap"] = row_gap
        sc.cache["card"] = rounded_card(st.cw, h, b.c["paper"], border=b.c["rule"])
        sc.cache["h"] = h

    def draw(frame, t, dur, st, sc):
        b = st.b
        h = sc.cache["h"]
        pad_y = sc.cache["pad_y"]
        row_gap = sc.cache["row_gap"]
        avail = st.content_bottom - st.content_top
        top = st.content_top + max(16, (avail - h) * 0.36)
        p = lift(prog(t, 0, 0.55))
        oy = (1 - p) * 44
        st.place_card(frame, sc.cache["card"], (st.x0, top + oy), opacity=p, tag="explain:card")
        x = st.x0 + 52
        y = top + oy + pad_y
        lab = sc.cache["label"]
        st.place(frame, lab, (x, y), p)
        y += lab.height + 24
        tt = sc.cache["title"]
        for r in tt.marks:
            marker_local(frame, r, inout(prog(t, 0.45, 0.5)), b.c["sun"], False, x, y)
        st.place(frame, tt.image, (x, y), p, tag="explain:title")
        y += tt.image.height + 26
        d = ImageDraw.Draw(frame)
        for i, r in enumerate(sc.cache["rows"]):
            q = lift(prog(t, 0.6 + i * 0.35, 0.5))
            if q > 0:
                d.ellipse((x + 4, y + 20, x + 20, y + 36), fill=b.c["sun"][:3] + (int(255 * q),))
                for m in r.marks:
                    marker_local(frame, m, inout(prog(t, 0.8 + i * 0.35, 0.45)), b.c["marker"], False, x + 42, y + (1 - q) * 20)
                st.place(frame, r.image, (x + 42, y + (1 - q) * 20), q)
            y += r.image.height + row_gap
        ex = sc.cache["ex"]
        if ex:
            y += 18
            q = lift(prog(t, 0.7 + len(sc.cache["rows"]) * 0.35, 0.5))
            if q > 0:
                d.line((x, y, x + st.cw - 104, y), fill=b.c["rule"], width=2)
                st.place(frame, ex.image, (x, y + 26 + (1 - q) * 18), q)

    n = len(lines)
    return Scene(key, bg="paper", min_dur=2.4 + 0.5 * n, narration=say, subtitle=show, setup=setup, draw=draw,
                 sfx=[(0.6 + i * 0.35, "tick_soft") for i in range(n)])


def point_scene(st: Stage, ep: dict, idx: int, total: int, title: str, body: str, key: str) -> Scene:
    say, show = voice(ep, key, plain(title))

    def setup(st, sc):
        b = st.b
        avail = st.content_bottom - st.content_top - 70
        body_sz, num_sz, title_max = 44, 176, 72
        for _ in range(5):
            num = render_text(b, f"{idx:02d}", "serif_bold", num_sz, 600, color="accent")
            tt = render_text(b, title, "serif_bold", fit_size(b, title, "serif_bold", st.cw - 16, title_max, 44), st.cw - 12, color="ink", leading=1.32)
            bd = render_text(b, body, "sans_regular", body_sz, st.cw - 24, color="text", leading=1.50)
            est = num.image.height + 54 + tt.image.height + 40 + bd.image.height
            if est <= avail or body_sz <= 34:
                break
            body_sz -= 3
            num_sz -= 16
            title_max -= 4
        sc.cache["num"] = num
        sc.cache["title"] = tt
        sc.cache["body"] = bd

    def draw(frame, t, dur, st, sc):
        b = st.b
        num = sc.cache["num"].image
        tt = sc.cache["title"]
        bd = sc.cache["body"]
        total_h = num.height + 56 + tt.image.height + 38 + bd.image.height
        avail = st.content_bottom - st.content_top - 48
        y = st.content_top + max(24, (avail - total_h) * 0.32)
        rise(st, frame, num, st.x0, y, t, 0.0, dy=52, tag="point:num")
        y += num.height + 10
        d = ImageDraw.Draw(frame)
        lw = int(st.cw * 0.22 * lift(prog(t, 0.2, 0.6)))
        d.line((st.x0, y, st.x0 + lw, y), fill=b.c["ink"], width=4)
        y += 46
        p = lift(prog(t, 0.25, 0.6))
        for r in tt.marks:
            marker_local(frame, r, inout(prog(t, 0.75, 0.5)), b.c["marker"], False, st.x0, y + (1 - p) * 36)
        st.place(frame, tt.image, (st.x0, y + (1 - p) * 36), p, tag="point:title")
        y += tt.image.height + 38
        for r in bd.marks:
            marker_local(frame, r, inout(prog(t, 1.0, 0.5)), b.c["marker"], False, st.x0, y)
        rise(st, frame, bd.image, st.x0, y, t, 0.5, tag="point:body")
        # pager dots
        py = st.content_bottom - 26
        for i in range(total):
            cx = st.x0 + i * 34
            fill = b.c["action"] if i == idx - 1 else b.c["rule"]
            d.ellipse((cx, py, cx + 16, py + 16), fill=fill)

    return Scene(key, bg="paper", min_dur=3.2, narration=say, subtitle=show, setup=setup, draw=draw, sfx=[(0.0, "whoosh_soft")])
