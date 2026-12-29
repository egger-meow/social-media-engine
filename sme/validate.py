"""Campaign validation: schema checks, brand claims linter, English sanity checks, polyphone hints, and glyph QA."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import load_brand
from .qa.fonts import check_glyphs, strip_markup

VIDEO_TEMPLATES = frozenset({"quiz_challenge", "common_mistake", "parent_insight", "exam_sprint", "product_showcase", "hyperframes"})
CAROUSEL_TEMPLATES = frozenset({"carousel_cards"})
VALID_FORMATS = frozenset({"short_video", "carousel"})

_FORBIDDEN_GUARANTEE = re.compile(
    r"(保證\s*A\+\+|保證高分|保證進步|保證提分|包過|一定考高分|再不補就來不及|絕對滿分|100%\s*提分|100%\s*考上)",
    re.I,
)
_NUMERIC_CLAIM = re.compile(
    r"(\d+(?:\.\d+)?\s*%|九成|八成|七成|超過\s*\d+\s*位(?:學生|家長|孩子)|上萬名(?:學生|家長))",
)
_OWNER_APPROVAL_RULES = (
    ("pricing", re.compile(r"(NT\$|\$\s*\d+|299\s*元|699\s*元|首扣|月費\s*\d+)", re.I)),
    ("founder_credentials", re.compile(r"(侯均頲|陽明交大|陽明交通大學|多益金色|學測頂標|會考英文\s*A\+\+\s*創作者)")),
    ("free_first_week", re.compile(r"(免費名額|保證有位|現在馬上開通)")),
)
_TESTIMONIAL_PAT = re.compile(r"(媽媽說|爸爸說|家長回饋|學生見證|家長見證|真實好評|家長評價)")
_DUP_WORD_PAT = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.I)
_POLYPHONE_OR_MIX = re.compile(r"(奇數|偶數|會考|重讀|銀行|行不行|音樂|快樂|A\+\+|NT\$|\bvs\.?\b|\bread\b|\blive\b|\bwind\b)", re.I)


def collect_visible_texts(ep: dict) -> list[str]:
    texts: list[str] = []
    def add(val: Any) -> None:
        if isinstance(val, str) and val.strip():
            texts.append(val)
        elif isinstance(val, dict):
            if isinstance(val.get("show"), str):
                texts.append(val["show"])
        elif isinstance(val, list):
            for x in val:
                add(x)

    for k in ("title", "topic", "sentence", "hint", "closing"):
        add(ep.get(k))
    hook = ep.get("hook") or {}
    for k in ("text", "kicker", "tease", "cover_title", "cover_subtitle"):
        add(hook.get(k))
    q = ep.get("question") or {}
    add(q.get("category"))
    add(q.get("prompt"))
    add(q.get("options"))
    m = ep.get("mistake") or {}
    for k in ("label", "wrong", "right", "note"):
        add(m.get(k))
    ex = ep.get("explain") or {}
    add(ex.get("label"))
    add(ex.get("title"))
    add(ex.get("points"))
    add(ex.get("example"))
    for p in ep.get("points") or []:
        add(p.get("title"))
        add(p.get("body"))
    tk = ep.get("takeaway") or {}
    add(tk.get("title"))
    add(tk.get("points"))
    add(tk.get("example"))
    for c in ep.get("cards") or []:
        for k in ("title", "pattern", "example", "tip"):
            add(c.get(k))
    cl = ep.get("checklist") or {}
    add(cl.get("title"))
    add(cl.get("points"))
    add(cl.get("example"))
    for s in ep.get("steps") or []:
        for k in ("step", "title", "body"):
            add(s.get(k))
    bf = ep.get("benefits") or {}
    add(bf.get("title"))
    add(bf.get("points"))
    add(bf.get("example"))
    for sl in ep.get("slides") or []:
        for k in ("kicker", "title", "body", "example", "badge"):
            add(sl.get(k))
    cta = ep.get("cta") or {}
    for k in ("comment_prompt", "button", "tagline", "say"):
        add(cta.get(k))
    for _, v in (ep.get("voice") or {}).items():
        add(v)
    return texts


def _lint_claims(ep: dict, eid: str, errors: list[str], warnings: list[str]) -> None:
    approved = set(ep.get("owner_approved_claims") or [])
    sources = [s for s in (ep.get("sources") or []) if isinstance(s, str) and s.startswith(("http://", "https://"))]
    all_text = "\n".join(strip_markup(t) for t in collect_visible_texts(ep))
    for voice in (ep.get("voice") or {}).values():
        if isinstance(voice, dict):
            all_text += "\n" + str(voice.get("say", ""))
    for extra_key in ("caption_summary", "caption_notes", "yt_title", "hashtags"):
        extra_val = ep.get(extra_key) or ""
        if extra_val:
            all_text += "\n" + str(extra_val)

    claims = ep.get("claim_ids", [])
    if not isinstance(claims, list) or not all(isinstance(c, str) for c in claims):
        errors.append(f"[{eid}] claim_ids must be a list of strings")
        claims = []
    if re.search(r"reviewer|AI\s*(?:作答|錯題|批改|講評|分析|檢討)|人工智慧.{0,4}分析", all_text, re.I):
        if "reviewer" not in claims:
            errors.append(f"[{eid}] AI review copy requires claim_ids including reviewer")
    if "reviewer" in claims:
        warnings.append(f"[{eid}] Reviewer public demo, production status unverified, internal preview")
    for m in _FORBIDDEN_GUARANTEE.finditer(all_text):
        errors.append(f"[{eid}] forbidden claim/fearmongering phrase: '{m.group(0)}'")

    for m in _NUMERIC_CLAIM.finditer(all_text):
        if not sources:
            errors.append(f"[{eid}] unverified numeric/rate claim '{m.group(0)}' requires a cited URL in 'sources'")

    for claim_id, pat in _OWNER_APPROVAL_RULES:
        m = pat.search(all_text)
        if m and claim_id not in approved:
            errors.append(
                f"[{eid}] claim '{m.group(0)}' requires owner approval ('owner_approved_claims': ['{claim_id}'])"
            )

    m_test = _TESTIMONIAL_PAT.search(all_text)
    if m_test:
        if not ep.get("verified_testimonial_consent"):
            errors.append(f"[{eid}] testimonial phrase '{m_test.group(0)}' requires 'verified_testimonial_consent': true")
        else:
            warnings.append(f"[{eid}] contains testimonial phrase '{m_test.group(0)}' — confirm privacy masking")


def _lint_english_and_voice(ep: dict, eid: str, errors: list[str], warnings: list[str]) -> None:
    check_fields: list[str] = []
    if ep.get("question"):
        check_fields.append(str(ep["question"].get("prompt", "")))
        check_fields.extend(str(o) for o in (ep["question"].get("options") or []))
    if ep.get("mistake"):
        check_fields.extend([str(ep["mistake"].get("wrong", "")), str(ep["mistake"].get("right", ""))])
    if ep.get("explain") and ep["explain"].get("example"):
        check_fields.append(str(ep["explain"]["example"]))

    for txt in check_fields:
        clean = strip_markup(txt)
        dm = _DUP_WORD_PAT.search(clean)
        if dm:
            errors.append(f"[{eid}] duplicate adjacent English word '{dm.group(0)}' in '{clean[:60]}'")

    voice = ep.get("voice") or {}
    for k, v in voice.items():
        if isinstance(v, str) and _POLYPHONE_OR_MIX.search(v):
            warnings.append(
                f"[{eid}] voice.{k} has polyphone/mixed English token without {{\"say\":..., \"show\":...}} split"
            )


def _validate_template(ep: dict, eid: str, errors: list[str], warnings: list[str]) -> None:
    fmt = ep.get("format", "short_video")
    tpl = ep.get("template", "")
    if fmt not in VALID_FORMATS:
        errors.append(f"[{eid}] invalid format '{fmt}' (expected one of {sorted(VALID_FORMATS)})")
        return

    if fmt == "carousel":
        if tpl not in CAROUSEL_TEMPLATES:
            errors.append(f"[{eid}] carousel format requires template in {sorted(CAROUSEL_TEMPLATES)}, got '{tpl}'")
        slides = ep.get("slides") or []
        if not (3 <= len(slides) <= 8):
            errors.append(f"[{eid}] carousel requires 3-8 slides, got {len(slides)}")
        for i, sl in enumerate(slides):
            if not (sl.get("title") or "").strip():
                errors.append(f"[{eid}] slide[{i}] missing title")
        return

    if tpl not in VIDEO_TEMPLATES:
        errors.append(f"[{eid}] invalid video template '{tpl}' (expected one of {sorted(VIDEO_TEMPLATES)})")
        return

    hook = ep.get("hook") or {}
    for field in ("text", "type", "hypothesis"):
        if not str(hook.get(field, "")).strip():
            errors.append(f"[{eid}] short_video requires non-empty hook.{field}")

    if tpl == "quiz_challenge":
        q = ep.get("question") or {}
        opts = q.get("options") or []
        if not str(q.get("prompt", "")).strip():
            errors.append(f"[{eid}] quiz_challenge requires question.prompt")
        if not (2 <= len(opts) <= 4):
            errors.append(f"[{eid}] quiz_challenge requires 2-4 options, got {len(opts)}")
        cleaned_opts = [strip_markup(str(o)).strip().lower() for o in opts]
        if any(not o for o in cleaned_opts):
            errors.append(f"[{eid}] quiz_challenge has empty option")
        if len(set(cleaned_opts)) != len(cleaned_opts):
            errors.append(f"[{eid}] quiz_challenge has duplicate options")
        ans = q.get("answer_index")
        if not isinstance(ans, int) or not (0 <= ans < len(opts)):
            errors.append(f"[{eid}] quiz_challenge answer_index {ans!r} out of range for {len(opts)} options")
        ex = ep.get("explain") or {}
        if not str(ex.get("title", "")).strip() or not (ex.get("points") or []):
            errors.append(f"[{eid}] quiz_challenge requires explain.title and explain.points")

    elif tpl == "common_mistake":
        m = ep.get("mistake") or {}
        wrong = strip_markup(str(m.get("wrong", ""))).strip()
        right = strip_markup(str(m.get("right", ""))).strip()
        if not wrong or not right:
            errors.append(f"[{eid}] common_mistake requires mistake.wrong and mistake.right")
        elif wrong == right:
            errors.append(f"[{eid}] common_mistake mistake.wrong and mistake.right must differ")
        ex = ep.get("explain") or {}
        if not str(ex.get("title", "")).strip() or not (ex.get("points") or []):
            errors.append(f"[{eid}] common_mistake requires explain.title and explain.points")

    elif tpl == "parent_insight":
        pts = ep.get("points") or []
        if not (2 <= len(pts) <= 4):
            errors.append(f"[{eid}] parent_insight requires 2-4 points, got {len(pts)}")
        for i, p in enumerate(pts):
            if not str(p.get("title", "")).strip() or not str(p.get("body", "")).strip():
                errors.append(f"[{eid}] parent_insight points[{i}] requires title and body")

    elif tpl == "exam_sprint":
        cards = ep.get("cards") or []
        if not (2 <= len(cards) <= 4):
            errors.append(f"[{eid}] exam_sprint requires 2-4 cards, got {len(cards)}")
        for i, c in enumerate(cards):
            for k in ("title", "pattern", "example"):
                if not str(c.get(k, "")).strip():
                    errors.append(f"[{eid}] exam_sprint cards[{i}] missing {k}")

    elif tpl == "product_showcase":
        steps = ep.get("steps") or []
        if not (2 <= len(steps) <= 4):
            errors.append(f"[{eid}] product_showcase requires 2-4 steps, got {len(steps)}")
        bf = ep.get("benefits") or {}
        if not str(bf.get("title", "")).strip() or not (bf.get("points") or []):
            errors.append(f"[{eid}] product_showcase requires benefits.title and benefits.points")

    elif tpl == "hyperframes":
        pdir = Path(str(ep.get("project_dir", "")))
        if not pdir.is_dir() or not (pdir / "index.html").exists():
            errors.append(f"[{eid}] hyperframes project_dir missing index.html: {pdir}")
        dur = ep.get("duration_s", 15)
        if not (8 <= float(dur) <= 90):
            errors.append(f"[{eid}] hyperframes duration_s must be 8-90, got {dur}")
        if pdir.name == "paperbond-kinetic":
            for field in ("sentence", "hint", "closing"):
                if not isinstance(ep.get(field), str) or not ep[field].strip():
                    errors.append(f"[{eid}] missing {field}")


def validate_campaign(campaign: dict, brand_override: str | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    cid = str(campaign.get("campaign_id", "")).strip()
    if not isinstance(campaign.get("campaign_id"), str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", campaign["campaign_id"]):
        errors.append("invalid campaign_id")
    if not cid:
        errors.append("missing top-level campaign_id")
    brand_id = brand_override or str(campaign.get("brand", "paperbond")).strip()
    brand = load_brand(brand_id)
    from .policy import SUPPORTED_PLATFORMS
    if "platforms" in campaign:
        targets = campaign["platforms"]
        if (not isinstance(targets, list) or not targets or
                any(not isinstance(t, str) or t not in SUPPORTED_PLATFORMS for t in targets)):
            errors.append("platforms must be a non-empty list of supported platforms")
    episodes = campaign.get("episodes") or []
    if not isinstance(episodes, list):
        episodes = []
    if not episodes:
        errors.append("campaign.episodes must be a non-empty list")

    seen_ids: set[str] = set()
    summaries: list[dict] = []
    for ep in episodes:
        if not isinstance(ep, dict):
            errors.append("expected episode object")
            continue
        eid = str(ep.get("id", "")).strip()
        if not isinstance(ep.get("id"), str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", ep["id"]):
            errors.append("invalid episode id")
        if not eid:
            errors.append("episode missing id")
            continue
        if eid in seen_ids:
            errors.append(f"[{eid}] duplicate episode id")
        seen_ids.add(eid)

        ep_errors: list[str] = []
        ep_warnings: list[str] = []
        _validate_template(ep, eid, ep_errors, ep_warnings)
        _lint_claims(ep, eid, ep_errors, ep_warnings)
        _lint_english_and_voice(ep, eid, ep_errors, ep_warnings)

        vis = collect_visible_texts(ep) + ["紙屬英文 PaperBond", "0123456789%→•"]
        glyph = check_glyphs(brand, vis)
        if not glyph["passed"]:
            sample = ", ".join(f"{m['char']}({m['codepoint']})" for m in glyph["missing"][:5])
            ep_errors.append(f"[{eid}] missing font glyphs ({glyph['missing_count']}): {sample} files={glyph['missing_files']}")

        errors.extend(ep_errors)
        warnings.extend(ep_warnings)
        summaries.append({
            "id": eid,
            "format": ep.get("format", "short_video"),
            "template": ep.get("template", ""),
            "hook_type": (ep.get("hook") or {}).get("type", ""),
            "errors": len(ep_errors),
            "warnings": len(ep_warnings),
            "checked_chars": glyph["checked_chars"],
        })

    return {
        "passed": len(errors) == 0,
        "campaign_id": cid,
        "brand": brand_id,
        "errors": errors,
        "warnings": warnings,
        "episode_summaries": summaries,
    }
