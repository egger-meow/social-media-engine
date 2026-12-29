"""Offline diagnostics for operators and token-limited workers."""
import importlib.util
import json
import os
import shutil
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from . import config, db
from .qa.fonts import check_glyphs


def doctor():
    cfg = config.settings()
    pub = cfg["publishing"]
    provider = cfg["tts"]["provider"]
    role = os.getenv("SME_ROLE", "creative")
    issues = []
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            issues.append("missing:" + name)
    if not check_glyphs(config.load_brand("paperbond"), ["紙屬英文", "English"])["passed"]:
        issues.append("fonts")
    try:
        with db.connect() as conn:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                issues.append("sqlite_integrity")
    except (OSError, sqlite3.Error):
        issues.append("sqlite_unavailable")
    if role not in {"creative", "publisher"}:
        issues.append("unknown_role")
    voice = []
    if provider == "silent":
        voice.append("preview_only")
    elif provider == "cartesia":
        if not os.getenv("CARTESIA_API_KEY"):
            voice.append("cartesia_key_missing")
        if not (cfg["tts"].get("cartesia", {}).get("voice_id") or os.getenv("CARTESIA_VOICE_ID")):
            voice.append("voice_missing")
    elif provider != "custom_cmd" or not cfg["tts"].get("custom_cmd", {}).get("template"):
        voice.append("invalid_tts")
    if not cfg["asr"].get("enabled") or not importlib.util.find_spec("faster_whisper"):
        voice.append("asr_unavailable")
    postiz = pub["postiz"]
    from .publish.postiz import api_key
    env_name = postiz.get("api_key_env", "POSTIZ_API_KEY")
    key = api_key(env_name) if role == "publisher" else (
        os.getenv(env_name) or os.getenv("POSTIZ_API_KEY") or os.getenv("POSTIZ_API_KEY_FILE"))
    if role == "creative" and key:
        issues.append("remove_publisher_credentials_from_creative_worker")
    network = []
    if role != "publisher":
        network.append("creative_only")
    if pub.get("enabled") is not True:
        network.append("disabled")
    if not key:
        network.append("missing_key")
    if postiz.get("base_url", "").rstrip("/") != "https://api.postiz.com/public/v1":
        network.append("invalid_endpoint")
    targets = sorted(k for k, v in postiz.get("integrations", {}).items() if str(v or "").strip())
    if not targets:
        network.append("no_accounts")
    return {"role": role, "local_issues": issues, "voice_issues": voice, "publisher_issues": network,
            "mapped": targets, "free_mb": shutil.disk_usage(config.DB_PATH.parent if
            config.DB_PATH.parent.exists() else Path.cwd()).free // 1048576, "network_checked": False}


def handoff(campaign, destination):
    """Stage only verified files. The operator controls subsequent approval and transfer."""
    from .evidence import verify, media_files
    from .policy import PolicyViolation, check_release
    from .validate import validate_campaign

    if not validate_campaign(campaign)["passed"]:
        raise PolicyViolation("invalid campaign, run validate first")
    if destination.exists():
        raise FileExistsError(destination)
    cid = campaign["campaign_id"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "bundle"
        for ep in campaign["episodes"]:
            relative = Path(cid) / ep["id"]
            source = config.OUT / relative
            report = source / "qa_report.json"
            if report.is_symlink() or source.resolve() != config.OUT.resolve() / relative:
                raise PolicyViolation("unexpected handoff path")
            qa = json.loads(report.read_text("utf-8"))
            check_release(ep, qa)
            verify(cid, ep, source, qa)
            target = stage / "out" / relative
            target.mkdir(parents=True)
            for media in media_files(ep, source):
                shutil.copyfile(media, target / media.name)
            verify(cid, ep, target, qa)
            (target / report.name).write_text(json.dumps(qa, ensure_ascii=False), "utf-8")
        (stage / "campaign.json").write_text(json.dumps(campaign, ensure_ascii=False, indent=2), "utf-8")
        stage.rename(destination)
    return {"staged": len(campaign["episodes"]), "destination": str(destination), "approved": False}


def queue():
    with db.connect() as conn:
        counts = dict(conn.execute("""
            SELECT status, COUNT(*) FROM publications WHERE adapter='postiz' GROUP BY status
        """))
        items = conn.execute("""
            SELECT episode_id, platform, mode, status, retries, next_retry_at, updated_at
            FROM publications WHERE adapter='postiz' AND status IN ('sending','unknown','failed')
            ORDER BY CASE WHEN status='unknown' THEN 0 WHEN status='sending' THEN 1 ELSE 2 END,
                     updated_at LIMIT 20
        """).fetchall()
    return {"counts": counts, "attention": [dict(r) for r in items]}


def backup(dest):
    if not config.DB_PATH.is_file():
        raise ValueError("no existing state database to back up")
    dest.touch(mode=0o600, exist_ok=False)
    try:
        with sqlite3.connect(config.DB_PATH) as src, sqlite3.connect(dest) as target:
            src.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("backup failed integrity check")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return {"saved": str(dest), "integrity": "ok"}
