"""Five reusable high-retention PaperBond editorial short-video templates.

1. quiz_challenge   — Open loop -> 5s ring countdown -> check stamp reveal -> explanation -> CTA
2. common_mistake   — Red-pen strike/circle mistake -> natural rewrite reveal -> explanation -> CTA
3. parent_insight   — Editorial numbered points (01/02/03) -> optional takeaway -> CTA
4. exam_sprint      — Dark Coast rule cards + paper example pairs -> 10s pre-exam checklist -> CTA
5. product_showcase — PaperBond 3-step personalized workflow deck (or Playwright clip) -> benefits -> CTA
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from .anim import back_out, clamp, inout, lift, paste, prog
from .components import (
    check_stamp,
    chip,
    cta_scene,
    explain_scene,
    fit_size,
    hook_scene,
    marker_local,
    point_scene,
    red_pen,
    ring_timer,
    rise,
    voice,
)
from .stage import Scene, Stage
from .text import CARD_PAD, Brand, plain, render_text, rounded_card


# ------------------------------------------------------------------ 1. quiz_challenge
def _quiz_layout(b: Brand, st: Stage, prompt: str, options: list[str], reveal: bool):
    inner = st.cw - 88
    q_size = fit_size(b, prompt, "serif_bold", inner, 52, 36)
    q_block = render_text(b, prompt, "serif_bold", q_size, inner, color="ink", leading=1.38)
    cat_pad = 86
    q_h = cat_pad + q_block.image.height + 44
    q_card = rounded_card(st.cw, q_h, b.c["paper"], border=b.c["rule"])

    avail_for_opts = (st.content_bottom - st.content_top) - (100 + q_h + 44)
    opt_gap = 18
    opt_size = 38
    max_opt_h = max(92, (avail_for_opts - opt_gap * (len(options) - 1)) // max(1, len(options)))
    opt_blocks = []
    for _ in range(4):
        opt_blocks = [render_text(b, o, "sans_bold", opt_size, st.cw - 170, color="ink", leading=1.28) for o in options]
        if max((ob.image.height + 34 for ob in opt_blocks), default=88) <= max_opt_h or opt_size <= 30:
            break
        opt_size -= 3
    opt_h = max(84, min(max_opt_h, max((ob.image.height + 36 for ob in opt_blocks), default=88)))
    return q_block, q_card, q_h, opt_blocks, opt_h, opt_gap


def _build_quiz_scenes(st: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    q = ep["question"]
    cat = q.get("category", "會考英文挑戰")
    prompt = q["prompt"]
    options = q["options"]
    ans = int(q["answer_index"])
    countdown = int(q.get("countdown_s", 5))
    letters = "ABCD"

    q_say, q_show = voice(ep, "question", plain(prompt))
    r_say, r_show = voice(ep, "reveal", f"答案是 {letters[ans]}，{plain(options[ans])}。")

    def setup_common(st, sc, reveal: bool):
        b = st.b
        q_text = prompt
        if reveal and "____" in prompt:
            q_text = prompt.replace("____", f"**{plain(options[ans])}**", 1)
        q_block, q_card, q_h, opt_blocks, opt_h, opt_gap = _quiz_layout(b, st, q_text, options, reveal)
        sc.cache["cat"] = chip(b, cat, fg="page", bg="action", border=None, size=28, pad=(22, 10))
        sc.cache["q_block"] = q_block
        sc.cache["q_card"] = q_card
        sc.cache["q_h"] = q_h
        sc.cache["opt_blocks"] = opt_blocks
        sc.cache["opt_h"] = opt_h
        sc.cache["opt_gap"] = opt_gap
        sc.cache["ans_label"] = chip(b, f"正確答案：{letters[ans]}", fg="page", bg="success", border=None, size=28, pad=(22, 10))
        opt_cards = []
        for i in range(len(options)):
            if reveal and i == ans:
                c = rounded_card(st.cw, opt_h, b.c["success_soft"], radius=22, shadow=True, border=b.c["success"])
            else:
                c = rounded_card(st.cw, opt_h, b.c["paper"], radius=22, shadow=False, border=b.c["rule"])
            opt_cards.append(c)
        sc.cache["opt_cards"] = opt_cards
        badges = []
        for i in range(len(options)):
            sz = 56
            im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            bg = b.c["success"] if (reveal and i == ans) else b.c["paper_deep"]
            fg = b.c["page"] if (reveal and i == ans) else b.c["ink"]
            d.ellipse((0, 0, sz - 1, sz - 1), fill=bg)
            f = b.font("serif_bold", 30)
            w = f.getlength(letters[i])
            d.text(((sz - w) / 2, 10), letters[i], font=f, fill=fg)
            badges.append(im)
        sc.cache["badges"] = badges

    def draw_quiz(frame, t, dur, st, sc):
        b = st.b
        q_h = sc.cache["q_h"]
        opt_h = sc.cache["opt_h"]
        opt_gap = sc.cache["opt_gap"]
        total_h = 84 + q_h + 36 + len(options) * opt_h + (len(options) - 1) * opt_gap
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(10, (avail - total_h) * 0.35)

        # Header row: category chip + countdown ring timer
        cat_img = sc.cache["cat"]
        rise(st, frame, cat_img, st.x0, y + 18, t, 0.0, dy=22, tag="quiz:cat")
        timer_start = 0.8
        rem = max(0.0, countdown - max(0.0, t - timer_start))
        timer_img = ring_timer(b, rem, float(countdown), size=84)
        st.place(frame, timer_img, (st.x1 - 84, y - 4), opacity=lift(prog(t, 0.1, 0.35)), tag="quiz:timer")
        y += 90

        # Question card
        p_q = lift(prog(t, 0.05, 0.5))
        qy = y + (1 - p_q) * 36
        st.place_card(frame, sc.cache["q_card"], (st.x0, qy), opacity=p_q, tag="quiz:qcard")
        qb = sc.cache["q_block"]
        for r in qb.marks:
            marker_local(frame, r, inout(prog(t, 0.65, 0.45)), b.c["marker"], False, st.x0 + 44, qy + 58)
        st.place(frame, qb.image, (st.x0 + 44, qy + 58), opacity=p_q, tag="quiz:prompt")
        y += q_h + 34

        # Options stagger
        for i, (card, badge, ob) in enumerate(zip(sc.cache["opt_cards"], sc.cache["badges"], sc.cache["opt_blocks"])):
            op = lift(prog(t, 0.25 + i * 0.10, 0.45))
            oy = y + (1 - op) * 28
            st.place(frame, card, (st.x0, oy), opacity=op, tag=f"quiz:opt{i}")
            st.place(frame, badge, (st.x0 + 24, oy + (opt_h - badge.height) // 2), opacity=op)
            st.place(frame, ob.image, (st.x0 + 100, oy + (opt_h - ob.image.height) // 2 + 2), opacity=op)
            y += opt_h + opt_gap

    def draw_reveal(frame, t, dur, st, sc):
        b = st.b
        q_h = sc.cache["q_h"]
        opt_h = sc.cache["opt_h"]
        opt_gap = sc.cache["opt_gap"]
        total_h = 84 + q_h + 36 + len(options) * opt_h + (len(options) - 1) * opt_gap
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(10, (avail - total_h) * 0.35)

        al = sc.cache["ans_label"]
        st.place(frame, al, (st.x0, y + 18), opacity=1.0, tag="reveal:badge")
        y += 90

        st.place_card(frame, sc.cache["q_card"], (st.x0, y), opacity=1.0, tag="reveal:qcard")
        qb = sc.cache["q_block"]
        st.place(frame, qb.image, (st.x0 + 44, y + 58), opacity=1.0, tag="reveal:prompt")
        y += q_h + 34

        for i, (card, badge, ob) in enumerate(zip(sc.cache["opt_cards"], sc.cache["badges"], sc.cache["opt_blocks"])):
            is_win = i == ans
            dim = 1.0 if is_win else (1.0 - 0.56 * lift(prog(t, 0.05, 0.35)))
            sc_win = 1.0 + 0.015 * math.sin(min(math.pi, prog(t, 0.08, 0.38) * math.pi)) if is_win else 1.0
            if is_win:
                st.place_card(frame, card, (st.x0, y), opacity=dim, scale=sc_win, tag=f"reveal:opt{i}")
            else:
                st.place(frame, card, (st.x0, y), opacity=dim, scale=sc_win, tag=f"reveal:opt{i}")
            st.place(frame, badge, (st.x0 + 24, y + (opt_h - badge.height) // 2), opacity=dim)
            st.place(frame, ob.image, (st.x0 + 100, y + (opt_h - ob.image.height) // 2 + 2), opacity=dim)
            if is_win:
                stamp_img = check_stamp(b, prog(t, 0.12, 0.52), size=min(76, opt_h - 14), color="success")
                st.place(frame, stamp_img, (st.x1 - stamp_img.width - 26, y + (opt_h - stamp_img.height) // 2), opacity=1.0)
            y += opt_h + opt_gap

    tick_sfx = [(0.8 + k * 1.0, "tick") for k in range(countdown)]
    ex = ep["explain"]
    return [
        hook_scene(st, ep),
        Scene(
            "quiz",
            bg="paper",
            min_dur=countdown + 1.4,
            fixed_dur=countdown + 1.5,
            narration=q_say,
            subtitle=q_show,
            setup=lambda s, sc: setup_common(s, sc, False),
            draw=draw_quiz,
            sfx=[(0.0, "whoosh_soft")] + tick_sfx,
        ),
        Scene(
            "reveal",
            bg="paper",
            min_dur=2.6,
            narration=r_say,
            subtitle=r_show,
            setup=lambda s, sc: setup_common(s, sc, True),
            draw=draw_reveal,
            sfx=[(0.12, "chime")],
        ),
        explain_scene(st, ep, ex["title"], ex["points"], ex.get("example", ""), key="explain", label=ex.get("label", "解析")),
        cta_scene(st, ep, brand_raw),
    ]


# ------------------------------------------------------------------ 2. common_mistake
def _build_mistake_scenes(st: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    m = ep["mistake"]
    wrong = m["wrong"]
    right = m["right"]
    note = m.get("note", "")
    c_say, c_show = voice(ep, "compare", f"常見誤寫是「{plain(wrong)}」，更自然的說法是「{plain(right)}」。")

    def setup_compare(st, sc):
        b = st.b
        inner = st.cw - 96
        w_sz = fit_size(b, wrong, "serif_bold", inner, 58, 38)
        r_sz = fit_size(b, right, "serif_bold", inner, 58, 38)
        sc.cache["w_chip"] = chip(b, "常見誤寫", fg="page", bg="error", border=None, size=28, pad=(22, 10))
        sc.cache["r_chip"] = chip(b, "自然寫法", fg="page", bg="success", border=None, size=28, pad=(22, 10))
        sc.cache["w_txt"] = render_text(b, wrong, "serif_bold", w_sz, inner, color="ink", leading=1.38)
        sc.cache["r_txt"] = render_text(b, right, "serif_bold", r_sz, inner, color="ink", leading=1.38)
        sc.cache["note"] = render_text(b, note, "sans_regular", 34, inner, color="muted", leading=1.38) if note else None
        wh = 44 + sc.cache["w_chip"].height + 26 + sc.cache["w_txt"].image.height + 52
        rh = 44 + sc.cache["r_chip"].height + 26 + sc.cache["r_txt"].image.height + (22 + sc.cache["note"].image.height if note else 0) + 52
        sc.cache["wh"] = wh
        sc.cache["rh"] = rh
        sc.cache["w_card"] = rounded_card(st.cw, wh, b.c["error_soft"], radius=28, shadow=True, border=b.c["error"])
        sc.cache["r_card"] = rounded_card(st.cw, rh, b.c["success_soft"], radius=28, shadow=True, border=b.c["success"])

    def draw_compare(frame, t, dur, st, sc):
        b = st.b
        wh, rh = sc.cache["wh"], sc.cache["rh"]
        gap = 58
        total_h = wh + gap + rh
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(20, (avail - total_h) * 0.36)

        # Wrong card
        p_w = lift(prog(t, 0.0, 0.5))
        wy = y + (1 - p_w) * 34
        st.place_card(frame, sc.cache["w_card"], (st.x0, wy), opacity=p_w, tag="mistake:wrong_card")
        st.place(frame, sc.cache["w_chip"], (st.x0 + 48, wy + 40), opacity=p_w)
        wt = sc.cache["w_txt"]
        wx, wty = st.x0 + 48, wy + 40 + sc.cache["w_chip"].height + 26
        st.place(frame, wt.image, (wx, wty), opacity=p_w, tag="mistake:wrong_text")
        if t >= 1.0:
            p_strike = inout(prog(t, 1.0, 0.35))
            p_circ = inout(prog(t, 1.25, 0.45))
            rects = wt.marks if wt.marks else [(0, 10, wt.image.width - 10, wt.image.height - 14)]
            for r in rects:
                red_pen(frame, r, p_strike, p_circ, b, wx, wty)

        # Arrow down
        y_arrow = y + wh + 14
        if t >= 1.65:
            pa = lift(prog(t, 1.65, 0.35))
            d = ImageDraw.Draw(frame)
            cx = st.x0 + st.cw // 2
            col = b.c["action"][:3] + (int(255 * pa),)
            d.line((cx, y_arrow, cx, y_arrow + 28), fill=col, width=5)
            d.line((cx - 12, y_arrow + 18, cx, y_arrow + 30, cx + 12, y_arrow + 18), fill=col, width=5)

        # Right card
        ry_base = y + wh + gap
        p_r = lift(prog(t, 1.85, 0.55))
        ry = ry_base + (1 - p_r) * 40
        st.place_card(frame, sc.cache["r_card"], (st.x0, ry), opacity=p_r, tag="mistake:right_card")
        st.place(frame, sc.cache["r_chip"], (st.x0 + 48, ry + 40), opacity=p_r)
        rt = sc.cache["r_txt"]
        rx, rty = st.x0 + 48, ry + 40 + sc.cache["r_chip"].height + 26
        st.place(frame, rt.image, (rx, rty), opacity=p_r, tag="mistake:right_text")
        if sc.cache["note"]:
            st.place(frame, sc.cache["note"].image, (rx, rty + rt.image.height + 20), opacity=p_r)
        if t >= 2.2:
            stamp_img = check_stamp(b, prog(t, 2.2, 0.5), size=74, color="success")
            st.place(frame, stamp_img, (st.x1 - 108, ry + 26), opacity=1.0)

    ex = ep["explain"]
    return [
        hook_scene(st, ep),
        Scene(
            "compare",
            bg="paper",
            min_dur=4.4,
            narration=c_say,
            subtitle=c_show,
            setup=setup_compare,
            draw=draw_compare,
            sfx=[(0.0, "whoosh_soft"), (1.05, "stamp"), (2.2, "chime")],
        ),
        explain_scene(st, ep, ex["title"], ex["points"], ex.get("example", ""), key="explain", label=ex.get("label", "為什麼會錯？")),
        cta_scene(st, ep, brand_raw),
    ]


# ------------------------------------------------------------------ 3. parent_insight
def _build_parent_scenes(st: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    scenes = [hook_scene(st, ep)]
    pts = ep["points"]
    for i, p in enumerate(pts, start=1):
        scenes.append(point_scene(st, ep, i, len(pts), p["title"], p["body"], key=f"point_{i}"))
    if ep.get("takeaway"):
        tk = ep["takeaway"]
        scenes.append(explain_scene(st, ep, tk["title"], tk["points"], tk.get("example", ""), key="takeaway", label=tk.get("label", "今晚就能試")))
    scenes.append(cta_scene(st, ep, brand_raw))
    return scenes


# ------------------------------------------------------------------ 4. exam_sprint
def _sprint_card_scene(st: Stage, ep: dict, idx: int, total: int, card: dict) -> Scene:
    key = f"card_{idx}"
    say, show = voice(ep, key, f"{plain(card['title'])}。{plain(card['pattern'])}。")

    def setup(st, sc):
        b = st.b
        inner = st.cw - 88
        sc.cache["pill"] = chip(b, f"重點 {idx} / {total}", fg="ink", bg="marker", border=None, size=28, pad=(22, 10))
        sc.cache["title"] = render_text(b, card["title"], "serif_bold", fit_size(b, card["title"], "serif_bold", st.cw - 16, 66, 44), st.cw - 12, color="ink", leading=1.32)
        pat_txt = render_text(b, card["pattern"], "serif_bold", fit_size(b, card["pattern"], "serif_bold", inner, 54, 36), inner, color="sun", leading=1.36)
        pat_h = pat_txt.image.height + 68
        pat_card = rounded_card(st.cw, pat_h, b.c["coast"], radius=26, shadow=True)
        pat_card.alpha_composite(pat_txt.image, (CARD_PAD + 44, CARD_PAD + 34))
        sc.cache["pat_card"] = pat_card
        sc.cache["pat_h"] = pat_h

        ex_txt = render_text(b, card["example"], "serif_regular", fit_size(b, card["example"], "serif_regular", inner, 46, 34), inner, color="ink", leading=1.45)
        tip = card.get("tip", "")
        tip_txt = render_text(b, tip, "sans_regular", 34, inner, color="muted", leading=1.38) if tip else None
        ex_h = 44 + ex_txt.image.height + (22 + tip_txt.image.height if tip_txt else 0) + 44
        ex_card = rounded_card(st.cw, ex_h, b.c["paper"], radius=26, shadow=True, border=b.c["rule"])
        sc.cache["ex_card"] = ex_card
        sc.cache["ex_txt"] = ex_txt
        sc.cache["tip_txt"] = tip_txt
        sc.cache["ex_h"] = ex_h

    def draw(frame, t, dur, st, sc):
        b = st.b
        pill = sc.cache["pill"]
        tt = sc.cache["title"]
        pat_h = sc.cache["pat_h"]
        ex_h = sc.cache["ex_h"]
        total_h = pill.height + 24 + tt.image.height + 34 + pat_h + 28 + ex_h
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(14, (avail - total_h) * 0.36)

        rise(st, frame, pill, st.x0, y, t, 0.0, dy=20, tag=f"{key}:pill")
        y += pill.height + 24
        rise(st, frame, tt.image, st.x0, y, t, 0.1, dy=28, tag=f"{key}:title")
        y += tt.image.height + 34
        rise(st, frame, sc.cache["pat_card"], st.x0, y, t, 0.25, dy=34, tag=f"{key}:pat", card=True)
        y += pat_h + 28
        p_ex = lift(prog(t, 0.55, 0.5))
        ey = y + (1 - p_ex) * 34
        st.place_card(frame, sc.cache["ex_card"], (st.x0, ey), opacity=p_ex, tag=f"{key}:ex_card")
        et = sc.cache["ex_txt"]
        ex_x, ex_y = st.x0 + 44, ey + 44
        for r in et.marks:
            marker_local(frame, r, inout(prog(t, 0.95, 0.45)), b.c["marker"], False, ex_x, ex_y)
        st.place(frame, et.image, (ex_x, ex_y), opacity=p_ex, tag=f"{key}:ex")
        if sc.cache["tip_txt"]:
            st.place(frame, sc.cache["tip_txt"].image, (ex_x, ex_y + et.image.height + 22), opacity=p_ex)

    return Scene(key, bg="paper", min_dur=3.1, narration=say, subtitle=show, setup=setup, draw=draw, sfx=[(0.0, "whoosh_soft"), (0.6, "tick_soft")])


def _build_sprint_scenes(st: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    scenes = [hook_scene(st, ep)]
    cards = ep["cards"]
    for i, c in enumerate(cards, start=1):
        scenes.append(_sprint_card_scene(st, ep, i, len(cards), c))
    if ep.get("checklist"):
        cl = ep["checklist"]
        scenes.append(explain_scene(st, ep, cl["title"], cl["points"], cl.get("example", ""), key="checklist", label=cl.get("label", "考前 10 秒快篩")))
    scenes.append(cta_scene(st, ep, brand_raw))
    return scenes


# ------------------------------------------------------------------ 5. product_showcase
def _extract_demo_frames(mp4_path: Path, max_frames=120) -> list[Image.Image]:
    # Decode this clip alone, bounded in both dimensions. Never share stale frame directories.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
            "-i", str(mp4_path.resolve()), "-vf", "scale=390:844:force_original_aspect_ratio=decrease,fps=15",
            "-frames:v", str(max_frames), str(Path(tmp) / "f_%04d.png"),
        ], check=True, timeout=90)
        frames = [Image.open(p).convert("RGBA") for p in sorted(Path(tmp).glob("f_*.png"))]
        if not frames:
            raise ValueError("empty product demo")
        return frames


def _build_showcase_scenes(st: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    steps = ep["steps"]
    s_say, s_show = voice(ep, "showcase", "只要三步，就能為孩子準備一份對齊段考、又貼近興趣的英文教材。")
    demo_video = Path(ep["demo_video"]) if ep.get("demo_video") else None
    demo_frames = _extract_demo_frames(demo_video) if demo_video else []

    def setup_showcase(st, sc):
        b = st.b
        sc.cache["header"] = render_text(b, "紙屬英文怎麼運作？", "serif_bold", 54, st.cw, color="ink", align="center")
        sc.cache["demo_frames"] = demo_frames
        if demo_frames:
            sc.cache["notes"] = [
                (render_text(b, f"0{i}   " + step["title"], "serif_bold", 38, 350, color="action"),
                 render_text(b, step["body"], "sans_regular", 31, 320, color="text"))
                for i, step in enumerate(steps, 1)]
            return
        inner = st.cw - 140
        built = []
        avail = st.content_bottom - st.content_top - 120
        gap = 26
        per_h = max(160, min(230, (avail - gap * (len(steps) - 1)) // max(1, len(steps))))
        for i, item in enumerate(steps, start=1):
            badge_sz = 66
            bdg = Image.new("RGBA", (badge_sz, badge_sz), (0, 0, 0, 0))
            d = ImageDraw.Draw(bdg)
            d.ellipse((0, 0, badge_sz - 1, badge_sz - 1), fill=b.c["coast"] if i == 1 else b.c["action"])
            f = b.font("serif_bold", 30)
            num_s = f"0{i}"
            d.text(((badge_sz - f.getlength(num_s)) / 2, 16), num_s, font=f, fill=b.c["page"])
            tt = render_text(b, item["title"], "serif_bold", 40, inner, color="ink", leading=1.28)
            bt = render_text(b, item["body"], "sans_regular", 32, inner, color="text", leading=1.35)
            h = max(per_h, 36 + tt.image.height + 12 + bt.image.height + 34)
            card = rounded_card(st.cw, h, b.c["paper"], radius=26, shadow=True, border=b.c["rule"])
            built.append((bdg, tt, bt, card, h))
        sc.cache["steps"] = built
        sc.cache["gap"] = gap

    def draw_showcase(frame, t, dur, st, sc):
        b = st.b
        hdr = sc.cache["header"].image
        if sc.cache["demo_frames"]:
            frames = sc.cache["demo_frames"]
            y = st.content_top + 16
            rise(st, frame, hdr, st.x0, y, t, 0.0, dy=24, tag="show:header")
            y += hdr.height + 28
            df = frames[min(len(frames) - 1, int(t / dur * len(frames)))]
            bezel = rounded_card(df.width + 20, df.height + 20, b.c["coast"], radius=34, shadow=True)
            bezel.alpha_composite(df, (CARD_PAD + 10, CARD_PAD + 10))
            st.place_card(frame, bezel, (st.x0, y), tag="show:demo")
            notes = sc.cache["notes"]
            for i, (title, text) in enumerate(notes):
                x = st.x0 + 440
                offset = y + 30 + i * (810 // len(notes))
                if title.image.height + text.image.height + 24 > 810 // len(notes):
                    raise ValueError("shorten product demo notes")
                for j, layer in enumerate([title.image, text.image]):
                    rise(st, frame, layer, x, offset, t, .15 + i*.45, tag=f"note:{i}:{j}")
                    offset += layer.height + 16
            return

        built = sc.cache["steps"]
        gap = sc.cache["gap"]
        total_h = hdr.height + 44 + sum(x[4] for x in built) + gap * (len(built) - 1)
        avail = st.content_bottom - st.content_top
        y = st.content_top + max(10, (avail - total_h) * 0.36)
        rise(st, frame, hdr, st.x0, y, t, 0.0, dy=26, tag="show:header")
        y += hdr.height + 42

        d = ImageDraw.Draw(frame)
        for idx, (bdg, tt, bt, card, h) in enumerate(built):
            start = 0.25 + idx * 0.55
            p = lift(prog(t, start, 0.55))
            cy = y + (1 - p) * 34
            st.place_card(frame, card, (st.x0, cy), opacity=p, tag=f"show:step{idx}")
            st.place(frame, bdg, (st.x0 + 34, cy + (h - bdg.height) // 2), opacity=p)
            tx = st.x0 + 122
            th = tt.image.height + 10 + bt.image.height
            ty = cy + (h - th) // 2
            st.place(frame, tt.image, (tx, ty), opacity=p)
            st.place(frame, bt.image, (tx, ty + tt.image.height + 10), opacity=p)
            # Subtle connector line between steps
            if idx < len(built) - 1 and p > 0.6:
                lx = st.x0 + 67
                d.line((lx, cy + (h + bdg.height) // 2 + 4, lx, cy + h + gap - 4), fill=b.c["rule_strong"], width=3)
            y += h + gap

    bf = ep["benefits"]
    return [
        hook_scene(st, ep),
        Scene(
            "showcase",
            bg="paper",
            min_dur=4.4,
            narration=s_say,
            subtitle=s_show,
            setup=setup_showcase,
            draw=draw_showcase,
            sfx=[(0.25 + i * 0.55, "tick_soft") for i in range(len(steps))],
        ),
        explain_scene(st, ep, bf["title"], bf["points"], bf.get("example", ""), key="benefits", label=bf.get("label", "紙屬英文怎麼陪孩子讀")),
        cta_scene(st, ep, brand_raw),
    ]


# ------------------------------------------------------------------ Dispatcher
def build_scenes(stage: Stage, ep: dict, brand_raw: dict) -> list[Scene]:
    tpl = ep["template"]
    if tpl == "quiz_challenge":
        return _build_quiz_scenes(stage, ep, brand_raw)
    if tpl == "common_mistake":
        return _build_mistake_scenes(stage, ep, brand_raw)
    if tpl == "parent_insight":
        return _build_parent_scenes(stage, ep, brand_raw)
    if tpl == "exam_sprint":
        return _build_sprint_scenes(stage, ep, brand_raw)
    if tpl == "product_showcase":
        return _build_showcase_scenes(stage, ep, brand_raw)
    raise ValueError(f"unsupported video template: {tpl}")
