"""SQLite state store for episodes, content-hash cache, publications, metrics, experiments, and learning notes."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    brand_id TEXT NOT NULL,
    format TEXT NOT NULL,
    template TEXT NOT NULL,
    hook_id TEXT DEFAULT '',
    hook_type TEXT DEFAULT '',
    content_hash TEXT NOT NULL,
    qa_passed INTEGER NOT NULL DEFAULT 0,
    narration_verified INTEGER NOT NULL DEFAULT 0,
    output_dir TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    adapter TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    scheduled_at TEXT DEFAULT '',
    remote_post_id TEXT DEFAULT '',
    remote_url TEXT DEFAULT '',
    payload_hash TEXT DEFAULT '',
    retries INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT DEFAULT '',
    last_error TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(episode_id, platform, adapter)
);

CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    avg_watch_s REAL NOT NULL DEFAULT 0,
    completion_rate REAL NOT NULL DEFAULT 0,
    likes INTEGER NOT NULL DEFAULT 0,
    comments INTEGER NOT NULL DEFAULT 0,
    saves INTEGER NOT NULL DEFAULT 0,
    shares INTEGER NOT NULL DEFAULT 0,
    link_clicks INTEGER NOT NULL DEFAULT 0,
    qualified_signups INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'manual',
    captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metric_fields (
    metric_id INTEGER PRIMARY KEY REFERENCES metrics(id),
    fields TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS metrics_series ON metrics(episode_id, platform, captured_at);

CREATE TABLE IF NOT EXISTS conversions (
    event_id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('qualified_signup','first_payment','refund')),
    amount_twd INTEGER NOT NULL,
    payment_id TEXT,
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS conversions_window ON conversions(occurred_at, episode_id);

CREATE TABLE IF NOT EXISTS experiment_members (
    experiment_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    arm TEXT NOT NULL,
    PRIMARY KEY(experiment_id, episode_id)
);

CREATE TABLE IF NOT EXISTS experiments (
    id TEXT PRIMARY KEY,
    brand_id TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    variable TEXT NOT NULL,
    control_val TEXT NOT NULL,
    variant_val TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'all',
    format TEXT NOT NULL DEFAULT 'short_video',
    min_sample_size INTEGER NOT NULL DEFAULT 5,
    status TEXT NOT NULL DEFAULT 'active',
    conclusion TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    brand_id TEXT NOT NULL,
    week TEXT NOT NULL,
    topic TEXT NOT NULL,
    source_url TEXT NOT NULL,
    takeaways_json TEXT NOT NULL DEFAULT '[]',
    applied_to TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def content_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(SCHEMA)
    return conn


def init_db(db_path: Path | None = None) -> Path:
    path = Path(db_path or config.DB_PATH)
    conn = connect(path)
    conn.close()
    return path


def check_identity(conn, episode_id, campaign_id, brand_id, fmt, template, hook_id, hook_type):
    existing = conn.execute("SELECT * FROM episodes WHERE id=?", (episode_id,)).fetchone()
    if existing:
        changed = (existing["campaign_id"], existing["brand_id"], existing["format"],
                   existing["template"], existing["hook_id"], existing["hook_type"]) != (
                       campaign_id, brand_id, fmt, template, hook_id, hook_type)
        if changed and conn.execute("""
            SELECT 1 FROM conversions WHERE episode_id=?
            UNION ALL SELECT 1 FROM experiment_members WHERE episode_id=?
            UNION ALL SELECT 1 FROM metrics WHERE episode_id=?
            UNION ALL SELECT 1 FROM publications WHERE episode_id=? AND adapter='postiz'
        """, (episode_id,) * 4).fetchone():
            raise ValueError("observed episode identity is frozen, use a new episode ID")


def upsert_episode(
    *,
    episode_id: str,
    campaign_id: str,
    brand_id: str,
    fmt: str,
    template: str,
    hook_id: str,
    hook_type: str,
    digest: str,
    qa_passed: bool,
    narration_verified: bool,
    output_dir: str,
    meta: dict | None = None,
    db_path: Path | None = None,
) -> None:
    ts = now_iso()
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        check_identity(conn, episode_id, campaign_id, brand_id, fmt, template, hook_id, hook_type)
        conn.execute(
            """
            INSERT INTO episodes (
                id, campaign_id, brand_id, format, template, hook_id, hook_type,
                content_hash, qa_passed, narration_verified, output_dir, meta_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                campaign_id=excluded.campaign_id,
                brand_id=excluded.brand_id,
                format=excluded.format,
                template=excluded.template,
                hook_id=excluded.hook_id,
                hook_type=excluded.hook_type,
                content_hash=excluded.content_hash,
                qa_passed=excluded.qa_passed,
                narration_verified=excluded.narration_verified,
                output_dir=excluded.output_dir,
                meta_json=excluded.meta_json,
                updated_at=excluded.updated_at
            """,
            (
                episode_id,
                campaign_id,
                brand_id,
                fmt,
                template,
                hook_id,
                hook_type,
                digest,
                int(qa_passed),
                int(narration_verified),
                output_dir,
                json.dumps(meta or {}, ensure_ascii=False),
                ts,
            ),
        )


def get_episode(episode_id: str, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["qa_passed"] = bool(d["qa_passed"])
    d["narration_verified"] = bool(d["narration_verified"])
    d["meta"] = json.loads(d.get("meta_json") or "{}")
    return d


def recent_episodes(brand_id: str, limit: int = 12, db_path: Path | None = None) -> list[dict]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM episodes WHERE brand_id = ? ORDER BY updated_at DESC LIMIT ?",
            (brand_id, limit),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["qa_passed"] = bool(d["qa_passed"])
        d["narration_verified"] = bool(d["narration_verified"])
        d["meta"] = json.loads(d.get("meta_json") or "{}")
        out.append(d)
    return out


def get_publication(episode_id: str, platform: str, adapter: str, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM publications WHERE episode_id = ? AND platform = ? AND adapter = ?",
            (episode_id, platform, adapter),
        ).fetchone()
    return dict(row) if row else None


def upsert_publication(
    *,
    episode_id: str,
    platform: str,
    adapter: str,
    mode: str,
    status: str,
    scheduled_at: str = "",
    remote_post_id: str = "",
    remote_url: str = "",
    payload_hash: str = "",
    retries: int = 0,
    last_error: str = "",
    backoff_minutes: int | None = None,
    db_path: Path | None = None,
) -> None:
    ts = now_iso()
    next_retry = ""
    if status == "failed":
        mins = backoff_minutes if backoff_minutes is not None else min(360, 15 * (2 ** max(0, retries - 1)))
        next_retry = (datetime.now(timezone.utc) + timedelta(minutes=mins)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO publications (
                episode_id, platform, adapter, mode, status, scheduled_at,
                remote_post_id, remote_url, payload_hash, retries, next_retry_at,
                last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(episode_id, platform, adapter) DO UPDATE SET
                mode=excluded.mode,
                status=excluded.status,
                scheduled_at=excluded.scheduled_at,
                remote_post_id=CASE WHEN excluded.remote_post_id != '' THEN excluded.remote_post_id ELSE publications.remote_post_id END,
                remote_url=CASE WHEN excluded.remote_url != '' THEN excluded.remote_url ELSE publications.remote_url END,
                payload_hash=excluded.payload_hash,
                retries=excluded.retries,
                next_retry_at=excluded.next_retry_at,
                last_error=excluded.last_error,
                updated_at=excluded.updated_at
            """,
            (
                episode_id,
                platform,
                adapter,
                mode,
                status,
                scheduled_at,
                remote_post_id,
                remote_url,
                payload_hash,
                retries,
                next_retry,
                last_error[:500],
                ts,
                ts,
            ),
        )


def list_retryable_publications(adapter: str | None = None, max_retries: int = 5, db_path: Path | None = None) -> list[dict]:
    now = now_iso()
    query = "SELECT * FROM publications WHERE status = 'failed' AND retries < ? AND (next_retry_at = '' OR next_retry_at <= ?)"
    params: list[Any] = [max_retries, now]
    if adapter:
        query += " AND adapter = ?"
        params.append(adapter)
    query += " ORDER BY updated_at ASC"
    with connect(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def record_metric(
    *,
    episode_id: str,
    platform: str,
    views: int = 0,
    avg_watch_s: float = 0.0,
    completion_rate: float = 0.0,
    likes: int = 0,
    comments: int = 0,
    saves: int = 0,
    shares: int = 0,
    link_clicks: int = 0,
    qualified_signups: int = 0,
    source: str = "manual",
    captured_at: str | None = None,
    db_path: Path | None = None,
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO metrics (
                episode_id, platform, views, avg_watch_s, completion_rate,
                likes, comments, saves, shares, link_clicks, qualified_signups, source, captured_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                episode_id,
                platform,
                int(views),
                float(avg_watch_s),
                float(completion_rate),
                int(likes),
                int(comments),
                int(saves),
                int(shares),
                int(link_clicks),
                int(qualified_signups),
                source,
                captured_at or now_iso(),
            ),
        )


def upsert_experiment(
    *,
    exp_id: str,
    brand_id: str,
    hypothesis: str,
    variable: str,
    control_val: str,
    variant_val: str,
    platform: str = "all",
    fmt: str = "short_video",
    min_sample_size: int = 5,
    status: str = "active",
    conclusion: str = "",
    db_path: Path | None = None,
) -> None:
    ts = now_iso()
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO experiments (
                id, brand_id, hypothesis, variable, control_val, variant_val,
                platform, format, min_sample_size, status, conclusion, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                hypothesis=excluded.hypothesis,
                variable=excluded.variable,
                control_val=excluded.control_val,
                variant_val=excluded.variant_val,
                platform=excluded.platform,
                format=excluded.format,
                min_sample_size=excluded.min_sample_size,
                status=excluded.status,
                conclusion=excluded.conclusion,
                updated_at=excluded.updated_at
            """,
            (exp_id, brand_id, hypothesis, variable, control_val, variant_val, platform, fmt, min_sample_size, status, conclusion, ts, ts),
        )


def list_experiments(brand_id: str | None = None, status: str | None = None, db_path: Path | None = None) -> list[dict]:
    q = "SELECT * FROM experiments WHERE 1=1"
    params: list[Any] = []
    if brand_id:
        q += " AND brand_id = ?"
        params.append(brand_id)
    if status:
        q += " AND status = ?"
        params.append(status)
    q += " ORDER BY updated_at DESC"
    with connect(db_path) as conn:
        return [dict(r) for r in conn.execute(q, params).fetchall()]


def add_learning_note(
    *,
    brand_id: str,
    week: str,
    topic: str,
    source_url: str,
    takeaways: list[str],
    applied_to: str = "",
    db_path: Path | None = None,
) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO learning_notes (brand_id, week, topic, source_url, takeaways_json, applied_to, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (brand_id, week, topic, source_url, json.dumps(takeaways, ensure_ascii=False), applied_to, now_iso()),
        )
        return int(cur.lastrowid)


def list_learning_notes(brand_id: str, limit: int = 10, db_path: Path | None = None) -> list[dict]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM learning_notes WHERE brand_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (brand_id, limit),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["takeaways"] = json.loads(d.pop("takeaways_json") or "[]")
        out.append(d)
    return out


def reserve_post(eid, platform, adapter, mode, scheduled, digest):
    """Atomically reserve before upload. A crash leaves a visible hold, never a blind retry."""
    now = now_iso()
    with connect() as conn:
        cursor = conn.execute("""
            INSERT INTO publications
            (episode_id, platform, adapter, mode, status, scheduled_at, payload_hash, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'sending', ?, ?, ?, ?)
            ON CONFLICT(episode_id, platform, adapter) DO UPDATE SET
                status='sending', updated_at=excluded.updated_at, payload_hash=excluded.payload_hash
            WHERE publications.status='failed' AND publications.mode=excluded.mode
              AND publications.payload_hash=excluded.payload_hash
              AND publications.retries<5 AND publications.next_retry_at<=excluded.updated_at
        """, (eid, platform, adapter, mode, scheduled, digest, now, now))
        return cursor.rowcount == 1
