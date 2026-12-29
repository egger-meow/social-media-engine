"""Paths, settings and brand loading. Pure stdlib so Grokbot can import it cheaply."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANDS = ROOT / "brands"
OUT = Path(os.environ.get("SME_OUT", ROOT / "out"))
CACHE = Path(os.environ.get("SME_CACHE", ROOT / ".cache"))
DB_PATH = Path(os.environ.get("SME_DB", ROOT / "state" / "engine.sqlite3"))

DEFAULT_SETTINGS = {
    "timezone": "Asia/Taipei",
    "tts": {"provider": "silent", "cartesia": {"model_id": "sonic-2", "voice_id": "", "language": "zh"}},
    "asr": {"enabled": True, "model": "small", "min_similarity": 0.82},
    "render": {"fps": 30, "width": 1080, "height": 1920, "crf": 18, "preset": "medium"},
    "audio": {"target_lufs": -16.0, "lufs_tolerance": 1.0, "music_dir": "assets/music", "music_gain_db": -24},
    "publishing": {
        "enabled": False,
        "adapter": "export",
        "postiz": {"base_url": "https://api.postiz.com/public/v1", "api_key_env": "POSTIZ_API_KEY", "integrations": {}},
        "require_narration_verified": True,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@lru_cache(maxsize=1)
def settings() -> dict:
    """config/engine.json overrides defaults. Secrets come only from env vars."""
    path = Path(os.environ.get("SME_CONFIG", ROOT / "config" / "engine.json"))
    data = json.loads(path.read_text("utf-8")) if path.exists() else {}
    return _deep_merge(DEFAULT_SETTINGS, data)


@lru_cache(maxsize=8)
def load_brand(brand_id: str) -> dict:
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", brand_id):
        raise ValueError("invalid brand id")
    base = BRANDS / brand_id
    if not base.is_dir():
        raise FileNotFoundError(f"unknown brand '{brand_id}' (expected {base})")
    brand = json.loads((base / "brand.json").read_text("utf-8"))
    if os.name == "nt" and brand_id == "paperbond":
        fonts = brand["fonts"]
        folder = Path(os.getenv("SystemRoot", "C:/Windows")) / "Fonts"
        for role in fonts["files"]:
            family = "Serif" if role.startswith("serif") else "Sans"
            fonts["files"][role] = str(folder / f"Noto{family}TC-VF.ttf")
        fonts["ttc_index_tc"] = {"serif": 0, "sans": 0}
    for extra in ("claims", "hooks"):
        p = base / f"{extra}.json"
        brand[extra] = json.loads(p.read_text("utf-8")) if p.exists() else {}
    brand["_dir"] = str(base)
    return brand


def ensure_dirs() -> None:
    for d in (OUT, CACHE, DB_PATH.parent):
        d.mkdir(parents=True, exist_ok=True)
