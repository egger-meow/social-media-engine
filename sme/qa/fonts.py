"""Font glyph coverage checking using fontTools to prevent tofu/missing CJK or Latin glyphs."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont

_MARK_RE = re.compile(r"==|\*\*|__")


@lru_cache(maxsize=16)
def _load_cmap(font_path: str, ttc_index: int | None) -> frozenset[int]:
    p = Path(font_path)
    if not p.exists():
        raise FileNotFoundError(f"font file not found: {p}")
    if p.suffix.lower() == ".ttc":
        col = TTCollection(str(p))
        idx = int(ttc_index or 0)
        font = col.fonts[idx]
    else:
        font = TTFont(str(p))
    cmap = font.getBestCmap() or {}
    return frozenset(cmap.keys())


def strip_markup(text: str) -> str:
    return _MARK_RE.sub("", text or "")


def check_glyphs(brand: dict, texts: list[str]) -> dict:
    """Verify every non-whitespace visible character exists in every configured brand font."""
    files = brand.get("fonts", {}).get("files", {})
    ttc_idx = brand.get("fonts", {}).get("ttc_index_tc", {})
    unique_chars = sorted({ch for t in texts for ch in strip_markup(t) if not ch.isspace() and ch != "\u200b"})

    missing: list[dict] = []
    missing_files: list[str] = []
    for role, path in files.items():
        if not Path(path).exists():
            missing_files.append(f"{role}:{path}")
            continue
        idx = ttc_idx.get("serif" if role.startswith("serif") else "sans", 0)
        cmap = _load_cmap(path, idx)
        for ch in unique_chars:
            cp = ord(ch)
            if cp not in cmap:
                missing.append({"char": ch, "codepoint": f"U+{cp:04X}", "font": role})

    passed = not missing and not missing_files
    return {
        "passed": passed,
        "checked_chars": len(unique_chars),
        "missing_files": missing_files,
        "missing": missing[:40],
        "missing_count": len(missing),
    }
