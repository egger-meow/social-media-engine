"""Editorial cover generator (9:16 + 4:5 grid crop) and 4:5 Instagram/Threads/FB carousel slide renderer."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from ..qa.fonts import check_glyphs
from .components import chip, fit_size, marker_local
from .stage import Stage
from .text import CARD_PAD, Brand, plain, render_text, rounded_card


def render_cover(brand: Brand, ep: dict, out_9x16: Path, out_4x5: Path) -> dict:
    """Render Deep Coast editorial cover with center 1080x1350 crop guaranteed safe."""
    w, h = 1080, 1920
    st = Stage(brand, width=w, height=h, safe={"left": 84, "right": 84, "top": 310, "bottom": 310}, subtitles=False)
    frame = st.background("dark")

    hook = ep.get("hook") or {}
    title = hook.get("cover_title") or hook.get("text") or ep.get("title") or ep.get("topic") or "紙屬英文"
    kicker = hook.get("kicker") or "紙屬英文 · 每日微練習"
    subtitle = hook.get("cover_subtitle") or hook.get("tease") or brand.raw.get("tagline_zh", "")

    # Subtle background glyph
    deco_char = hook.get("deco", "?") if ep.get("template") == "quiz_challenge" else "Aa"
    deco = render_text(brand, deco_char, "serif_bold", 640, 900, color="sun").image
    st.place(frame, deco, (w - deco.width * 0.72, 920), opacity=0.06, tag="deco:cover")

    # Top wordmark inside 4:5 crop
    wm = render_text(brand, "紙屬英文  ·  PaperBond", "serif_bold", 34, 800, color="page")
    frame.alpha_composite(wm.image, (84, 340))
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((84, 398, 220, 405), 3, fill=brand.c["sun"])

    # Content block centered inside [460, 1460] (comfortably inside 4:5 crop [285, 1635])
    cw = w - 168
    k_img = chip(brand, kicker, fg="sun", bg=None, border="sun", size=34, pad=(28, 12))
    t_sz = fit_size(brand, title, "serif_bold", cw, 96, 56)
    tb = render_text(brand, title, "serif_bold", t_sz, cw, color="page", leading=1.34)
    sub_b = render_text(brand, subtitle, "sans_regular", 38, cw - 40, color="page", leading=1.42) if subtitle else None

    total_h = k_img.height + 46 + tb.image.height + (46 + sub_b.image.height if sub_b else 0)
    y = 440 + (920 - total_h) * 0.44
    frame.alpha_composite(k_img, (84, int(y)))
    y += k_img.height + 46
    for r in tb.marks:
        marker_local(frame, r, 1.0, brand.c["sun"], True, 84, y)
    frame.alpha_composite(tb.image, (84, int(y)))
    y += tb.image.height + 46
    if sub_b:
        frame.alpha_composite(sub_b.image, (84, int(y)))

    # Bottom footer inside 4:5 crop
    foot = render_text(brand, "paperbond.jjmowlab.com", "sans_regular", 30, cw, color="sun")
    d.line((84, 1510, w - 84, 1510), fill=brand.c["page"][:3] + (60,), width=2)
    frame.alpha_composite(foot.image, (84, 1532))

    out_9x16.parent.mkdir(parents=True, exist_ok=True)
    frame.convert("RGB").save(out_9x16, quality=95)
    # Center 4:5 crop (1080 x 1350) -> y in [285, 1635]
    crop_4x5 = frame.crop((0, 285, 1080, 1635)).convert("RGB")
    crop_4x5.save(out_4x5, quality=95)
    return {"cover_9x16": str(out_9x16), "cover_4x5": str(out_4x5)}


def render_carousel(brand: Brand, ep: dict, out_dir: Path) -> dict:
    """Render 1080x1350 (4:5) saveable editorial carousel slides + contact sheet."""
    w, h = 1080, 1350
    slides = ep["slides"]
    total = len(slides)
    out_dir.mkdir(parents=True, exist_ok=True)
    slide_paths: list[Path] = []
    all_texts: list[str] = []

    for i, sl in enumerate(slides, start=1):
        is_cover = i == 1
        is_cta = sl.get("kind") == "cta" or (i == total and sl.get("cta_button"))
        safe = {"left": 84, "right": 84, "top": 88, "bottom": 100}
        st = Stage(brand, width=w, height=h, safe=safe, subtitles=False)
        frame = st.background("dark" if is_cover else "paper")
        d = ImageDraw.Draw(frame)

        # Header chrome
        wm = render_text(brand, "紙屬英文  ·  PaperBond", "serif_bold", 28, 600, color="page" if is_cover else "muted")
        frame.alpha_composite(wm.image, (84, 72))
        pg = render_text(brand, f"{i:02d} / {total:02d}", "serif_bold", 28, 220, color="sun" if is_cover else "muted", align="right")
        frame.alpha_composite(pg.image, (w - 84 - pg.image.width, 72))
        d.line((84, 128, w - 84, 128), fill=(brand.c["page"][:3] + (60,)) if is_cover else brand.c["rule"], width=2)

        cw = w - 168
        kicker = sl.get("kicker", "")
        title = sl.get("title", "")
        body = sl.get("body", "")
        example = sl.get("example", "")
        all_texts.extend([kicker, title, body, example])

        if is_cover:
            deco = render_text(brand, sl.get("deco", "Aa"), "serif_bold", 540, 800, color="sun").image
            st.place(frame, deco, (w - deco.width * 0.72, 660), opacity=0.07)
            y = 320
            if kicker:
                k_img = chip(brand, kicker, fg="sun", bg=None, border="sun", size=32, pad=(26, 12))
                frame.alpha_composite(k_img, (84, y))
                y += k_img.height + 44
            t_sz = fit_size(brand, title, "serif_bold", cw, 92, 54)
            tb = render_text(brand, title, "serif_bold", t_sz, cw, color="page", leading=1.34)
            for r in tb.marks:
                marker_local(frame, r, 1.0, brand.c["sun"], True, 84, y)
            frame.alpha_composite(tb.image, (84, y))
            y += tb.image.height + 38
            if body:
                bb = render_text(brand, body, "sans_regular", 40, cw - 20, color="page", leading=1.48)
                frame.alpha_composite(bb.image, (84, y))
            sw = render_text(brand, "右滑閱讀  →", "sans_bold", 34, 400, color="sun")
            frame.alpha_composite(sw.image, (84, h - 134))
        elif is_cta:
            y = 260
            if kicker:
                k_img = chip(brand, kicker, fg="ink", bg="marker", border=None, size=34, pad=(28, 14))
                frame.alpha_composite(k_img, ((w - k_img.width) // 2, y))
                y += k_img.height + 70
            tb = render_text(brand, title, "serif_bold", fit_size(brand, title, "serif_bold", cw, 76, 48), cw, color="ink", align="center", leading=1.35)
            frame.alpha_composite(tb.image, (84, y))
            y += tb.image.height + 34
            if body:
                bb = render_text(brand, body, "sans_regular", 40, cw - 40, color="text", align="center", leading=1.50)
                frame.alpha_composite(bb.image, (84, y))
                y += bb.image.height + 64
            btn_label = sl.get("cta_button", brand.raw["cta"]["primary_zh"])
            btxt = render_text(brand, btn_label + "  →", "sans_bold", 44, cw - 120, color="page")
            bw, bh = btxt.image.width + 96, btxt.image.height + 46
            btn = rounded_card(bw, bh, brand.c["action"], radius=bh // 2, shadow=True)
            btn.alpha_composite(btxt.image, (CARD_PAD + 48, CARD_PAD + 23))
            st.place_card(frame, btn, ((w - bw) // 2, y), opacity=1.0)
            y += bh + 44
            url = render_text(brand, "paperbond.jjmowlab.com", "sans_regular", 32, cw, color="muted", align="center")
            frame.alpha_composite(url.image, (84, y))
        else:
            inner = cw - 96
            badge = sl.get("badge") or f"{i - 1:02d}"
            b_img = render_text(brand, badge, "serif_bold", 110, 320, color="accent")
            t_img = render_text(brand, title, "serif_bold", fit_size(brand, title, "serif_bold", inner, 60, 42), inner, color="ink", leading=1.34)
            bd_img = render_text(brand, body, "sans_regular", 40, inner, color="text", leading=1.54) if body else None
            ex_img = render_text(brand, example, "serif_regular", 38, inner - 32, color="action", leading=1.45) if example else None

            card_h = 56 + b_img.image.height + 16 + t_img.image.height + 28
            if bd_img:
                card_h += bd_img.image.height + 28
            if ex_img:
                card_h += ex_img.image.height + 52
            card_h += 40
            card_h = min(980, card_h)
            card = rounded_card(cw, card_h, brand.c["paper"], radius=28, shadow=True, border=brand.c["rule"])
            cy = 180 + max(0, (980 - card_h) // 2)
            st.place_card(frame, card, (84, cy), opacity=1.0)
            x, y = 84 + 48, cy + 44
            if kicker:
                k_img = chip(brand, kicker, fg="page", bg="action", border=None, size=26, pad=(20, 8))
                frame.alpha_composite(k_img, (w - 84 - 48 - k_img.width, y + 18))
            frame.alpha_composite(b_img.image, (x, y))
            y += b_img.image.height + 14
            for r in t_img.marks:
                marker_local(frame, r, 1.0, brand.c["marker"], False, x, y)
            frame.alpha_composite(t_img.image, (x, y))
            y += t_img.image.height + 26
            d.line((x, y, x + 160, y), fill=brand.c["ink"], width=4)
            y += 28
            if bd_img:
                for r in bd_img.marks:
                    marker_local(frame, r, 1.0, brand.c["marker"], False, x, y)
                frame.alpha_composite(bd_img.image, (x, y))
                y += bd_img.image.height + 28
            if ex_img:
                box_h = ex_img.image.height + 36
                d.rounded_rectangle((x, y, x + inner, y + box_h), 18, fill=brand.c["success_soft"], outline=brand.c["rule"], width=2)
                frame.alpha_composite(ex_img.image, (x + 20, y + 18))

        # Footer line for non-cover slides
        if not is_cover:
            ft = render_text(brand, "收藏起來，需要時再看一次  ·  paperbond.jjmowlab.com", "sans_regular", 26, cw, color="muted", align="center")
            frame.alpha_composite(ft.image, (84, h - 86))

        sp = out_dir / f"slide_{i:02d}.png"
        frame.convert("RGB").save(sp, quality=95)
        slide_paths.append(sp)

    # Save slide_01 as cover.png for unified publisher interface
    cover = out_dir / "cover.png"
    cover.write_bytes(slide_paths[0].read_bytes())

    # Contact sheet
    cs_path = out_dir / "contact_sheet.png"
    cols = min(3, len(slide_paths))
    rows = (len(slide_paths) + cols - 1) // cols
    tw, th = 360, 450
    sheet = Image.new("RGB", (cols * (tw + 20) + 20, rows * (th + 20) + 20), (24, 38, 31))
    for idx, p in enumerate(slide_paths):
        im = Image.open(p).resize((tw, th), Image.LANCZOS)
        r, c = divmod(idx, cols)
        sheet.paste(im, (20 + c * (tw + 20), 20 + r * (th + 20)))
    sheet.save(cs_path, quality=90)

    glyph = check_glyphs(brand.raw, all_texts + ["紙屬英文 PaperBond", "0123456789/→"])
    return {
        "slides": [str(p) for p in slide_paths],
        "cover": str(cover),
        "contact_sheet": str(cs_path),
        "font_check": glyph,
        "slide_count": len(slide_paths),
        "passed": glyph["passed"],
    }
