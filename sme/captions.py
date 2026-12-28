"""Platform-specific captions, hashtags, CTA, and UTM tracking URL builder."""
from __future__ import annotations

from urllib.parse import urlencode

from .render.text import plain


def utm_url(base_url: str, platform: str, campaign_id: str, episode_id: str, hook_type: str = "") -> str:
    sep = "&" if "?" in base_url else "?"
    params = {
        "utm_source": platform,
        "utm_medium": "organic_social",
        "utm_campaign": campaign_id,
        "utm_content": f"{episode_id}_{hook_type}" if hook_type else episode_id,
    }
    return f"{base_url}{sep}{urlencode(params)}"


def _clean_hook(ep: dict) -> str:
    hook = ep.get("hook") or {}
    txt = hook.get("text") or ep.get("title") or ep.get("topic") or ""
    return plain(txt).replace("\n", " ").strip()


def _tags(ep: dict, limit: int = 6) -> list[str]:
    base = ep.get("hashtags") or ["紙屬英文", "國中英文", "會考英文", "英文文法", "台灣家長"]
    seen = []
    for t in base:
        clean = t.strip().lstrip("#")
        if clean and clean not in seen:
            seen.append(clean)
    return [f"#{t}" for t in seen[:limit]]


def generate_captions(ep: dict, campaign_id: str, brand: dict, platforms: list[str]) -> dict[str, dict]:
    base_url = brand.get("cta", {}).get("link_utm_base", brand.get("url", "https://paperbond.jjmowlab.com/"))
    hook_line = _clean_hook(ep)
    hook_type = (ep.get("hook") or {}).get("type", "")
    eid = ep["id"]
    summary = ep.get("caption_summary") or brand.get("tagline_zh", "")
    prompt = (ep.get("cta") or {}).get("comment_prompt") or brand.get("cta", {}).get("comment_prompt_zh", "留言聊聊你的想法")
    primary_cta = (ep.get("cta") or {}).get("button") or brand.get("cta", {}).get("primary_zh", "免費看第一週教材")

    out: dict[str, dict] = {}
    for p in platforms:
        link = utm_url(base_url, p, campaign_id, eid, hook_type)
        if p == "instagram":
            tags = " ".join(_tags(ep, 6))
            text = (
                f"{hook_line}\n\n"
                f"{summary}\n\n"
                f"{prompt}\n"
                f"想認識個人化英文教材？點主頁連結免費看第一週教材（{brand.get('name_zh', '紙屬英文')}）。\n\n"
                f"{tags}"
            )
            out[p] = {"title": "", "text": text, "utm_url": link}
        elif p == "facebook":
            tags = " ".join(_tags(ep, 4))
            text = (
                f"{hook_line}\n\n"
                f"{summary}\n\n"
                f"{prompt}\n"
                f"{primary_cta}：{link}\n\n"
                f"{tags}"
            )
            out[p] = {"title": "", "text": text, "utm_url": link}
        elif p == "threads":
            tag = _tags(ep, 1)[0] if _tags(ep, 1) else ""
            text = f"{hook_line}\n\n{summary}\n{prompt} {tag}".strip()
            out[p] = {"title": "", "text": text[:490], "utm_url": link}
        elif p == "youtube":
            raw_title = ep.get("yt_title") or f"{hook_line} #Shorts"
            title = raw_title if len(raw_title) <= 100 else raw_title[:96] + "..."
            tags = " ".join(_tags(ep, 6))
            desc = (
                f"{summary}\n\n"
                f"{prompt}\n"
                f"{primary_cta}：{link}\n\n"
                f"紙屬英文 PaperBond｜給國小高年級到國中生的個人化英文教材，線上讀與答，也可列印。\n"
                f"{tags}"
            )
            out[p] = {"title": title, "text": desc, "utm_url": link}
        elif p == "tiktok":
            tags = " ".join(_tags(ep, 5))
            text = f"{hook_line} {prompt}\n{tags}"
            out[p] = {"title": "", "text": text[:220], "utm_url": link}
        elif p == "x":
            short_hook = hook_line[:90]
            text = f"{short_hook}\n\n{primary_cta} {link}"
            out[p] = {"title": "", "text": text[:275], "utm_url": link}
    return out
