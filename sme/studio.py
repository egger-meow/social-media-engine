"""Offline editorial desk. Audition alternative openings without TTS or encoding."""
import json
from html import escape
from pathlib import Path

from . import config
from .evidence import media_files, verify
from .policy import PolicyViolation
from .publish.base import build_schedule_plan
from .render.components import hook_scene
from .render.pipeline import _render_scene_frame
from .render.stage import Stage
from .render.text import Brand, plain
from .validate import validate_campaign


def variant(ep, alt):
    hook = {**ep["hook"], **alt}
    for field in ("id", "text", "type", "hypothesis"):
        if not alt.get(field):
            raise PolicyViolation(f"missing alternative hook {field}")
    speech = plain(alt["text"]).replace("\n", "")
    return {**ep, "hook": hook, "voice": {**ep.get("voice", {}),
            "hook": {"say": alt.get("say", speech), "show": speech}}}


def build(camp, start=None):
    brand = Brand(camp.get("brand", "paperbond"))
    cid = camp["campaign_id"]
    root = config.OUT / cid
    root.mkdir(parents=True, exist_ok=True)
    cfg = config.settings()
    slots = build_schedule_plan(camp, brand.raw, start_date=start,
                                tz_name=cfg["timezone"],
                                time_local=cfg["publishing"].get("default_time_local", "20:30"))
    cards, summary = [], []
    for ep, slot in zip(camp["episodes"], slots):
        eid = ep["id"]
        directory = root / eid
        directory.mkdir(exist_ok=True)
        status, media, hooks = "待製作", "", ""
        if ep.get("format") != "carousel" and ep.get("template") != "hyperframes":
            stage = Stage(brand)
            candidates = [ep] + [variant(ep, a) for a in camp.get("openings", {}).get(eid, [])]
            for i, candidate in enumerate(candidates):
                validation = validate_campaign({**camp, "episodes": [candidate]})
                if not validation["passed"]:
                    raise PolicyViolation(str(validation["errors"]))
                scene = hook_scene(stage, candidate)
                scene.setup(stage, scene)
                frame = _render_scene_frame(stage, scene, 1.5, 3, 1.5, 25, [], 0, {})
                frame.thumbnail((360, 640))
                file = f"opening-{i}.jpg"
                frame.convert("RGB").save(directory / file, quality=90)
                h = candidate["hook"]
                hooks += (f'<figure><img src="{eid}/{file}" alt="{escape(plain(h["text"]))}">'
                          f'<figcaption>{escape(h.get("id", str(i+1)))} · {escape(h["type"])}<p>{escape(h["hypothesis"])}</p></figcaption></figure>')
        report = directory / "qa_report.json"
        if report.exists():
            qa = json.loads(report.read_text("utf-8"))
            try:
                verify(cid, ep, directory, qa)
                slides = ep.get("format") == "carousel"
                status = ("檢查失敗" if not qa.get("passed") else "待目視審稿"
                          if slides or qa.get("narration_verified") else "預覽限定 · 旁白未驗證")
                if slides:
                    media = '<div class="strip">' + ''.join(
                        f'<img loading="lazy" src="{eid}/{escape(p.name)}" alt="輪播">'
                        for p in media_files(ep, directory)) + '</div>'
                else:
                    media = f'<video controls playsinline preload="none" poster="{eid}/cover.png" src="{eid}/video.mp4"></video>'
                media += f'<p><a href="{eid}/contact_sheet.png">檢查全片縮圖</a> · <a href="{eid}/qa_report.json">QA</a></p>'
            except PolicyViolation:
                status = "素材已變更 · 請重製"
        if "reviewer" in ep.get("claim_ids", []) or (report.exists() and qa.get("layout_checked") is False):
            status += " · 僅供內部預覽，請勿發布"
        copy = ''.join(f'<details><summary>{escape(k)}</summary><pre>{escape(v["title"])}\n{escape(v["text"])}</pre></details>'
                       for k,v in slot["captions"].items())
        title = escape(plain((ep.get("hook") or {}).get("text") or ep.get("topic") or eid))
        cards.append(f'''<article><small>{slot["scheduled_local"][:16].replace("T","　")}　/　{status}</small>
<h2>{title}</h2><div class="grid"><section>{media}</section><section>
<div class="strip">{hooks}</div>{copy}</section></div></article>''')
        summary.append([eid, status, len(slot["platforms"])])
    page = Path(__file__).with_name("studio.html").read_text(encoding="utf-8")
    dest = root / "index.html"
    dest.write_text(page.replace("<!--cards-->", "".join(cards)), encoding="utf-8")
    return {"review": str(dest), "items": summary, "planned": sum(s[2] for s in summary)}
