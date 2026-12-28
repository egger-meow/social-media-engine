"""Analytics aggregator, CSV/JSON metrics importer, Taiwan exam calendar hints, and compact Grokbot brief."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import db


def taiwan_exam_hint(today: date | None = None) -> dict:
    """Return current Taiwan junior-high academic calendar phase for timely exam_sprint topics."""
    d = today or date.today()
    m, day = d.month, d.day
    if m == 1 and day <= 20:
        return {"phase": "上學期第三次段考", "focus": "期末文法總複習、閱讀測驗時間分配", "exam_sprint_priority": "high"}
    if (m == 1 and day > 20) or (m == 2 and day <= 15):
        return {"phase": "寒假複習", "focus": "補齊上學期弱點、養成長文閱讀習慣", "exam_sprint_priority": "medium"}
    if (m == 2 and day > 15) or (m == 3 and day <= 28):
        return {"phase": "下學期第一次段考準備", "focus": "新單元核心文法、易混淆句型", "exam_sprint_priority": "high"}
    if (m == 4) or (m == 5 and day <= 18):
        return {"phase": "國中教育會考倒數", "focus": "高頻陷阱題、長篇閱讀推論、聽力關鍵字", "exam_sprint_priority": "high"}
    if (m == 5 and day > 18) or m == 6:
        return {"phase": "下學期第二次／期末段考", "focus": "時態與介系詞統整、常見中式英文錯誤", "exam_sprint_priority": "high"}
    if m in (7, 8):
        return {"phase": "暑假超前部署", "focus": "興趣英文閱讀、國小升國一銜接", "exam_sprint_priority": "low"}
    if m == 9 or (m == 10 and day <= 16):
        return {"phase": "上學期第一次段考", "focus": "段考核心句型、常錯單字搭配", "exam_sprint_priority": "high"}
    if (m == 10 and day > 16) or m == 11:
        return {"phase": "上學期第二次段考", "focus": "關係代名詞／被動語態等高頻文法", "exam_sprint_priority": "high"}
    return {"phase": "上學期第三次段考準備", "focus": "期末整合題型、考前 10 秒快篩", "exam_sprint_priority": "high"}


def import_metrics(path: Path, db_path: Path | None = None) -> dict:
    """Import real metrics from CSV or JSON. Never invents values."""
    count = 0
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text("utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("metrics") or [rows]
    elif path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    else:
        raise ValueError(f"unsupported metrics file format: {path.suffix} (use .json or .csv)")

    for r in rows:
        eid = str(r.get("episode_id", "")).strip()
        plat = str(r.get("platform", "")).strip()
        if not eid or not plat:
            continue
        db.record_metric(
            episode_id=eid,
            platform=plat,
            views=int(r.get("views") or 0),
            avg_watch_s=float(r.get("avg_watch_s") or 0),
            completion_rate=float(r.get("completion_rate") or 0),
            likes=int(r.get("likes") or 0),
            comments=int(r.get("comments") or 0),
            saves=int(r.get("saves") or 0),
            shares=int(r.get("shares") or 0),
            link_clicks=int(r.get("link_clicks") or 0),
            qualified_signups=int(r.get("qualified_signups") or 0),
            source=str(r.get("source") or path.name),
            captured_at=r.get("captured_at") or None,
            db_path=db_path,
        )
        count += 1
    return {"imported": count, "source": str(path)}


def _group_perf(rows: list[dict], key_field: str) -> list[dict]:
    buckets: dict[tuple, dict] = defaultdict(lambda: {
        "n": 0, "views": 0, "saves": 0, "shares": 0, "comments": 0,
        "clicks": 0, "signups": 0, "completion_sum": 0.0,
    })
    for r in rows:
        k = (r["platform"], r["format"], r.get(key_field) or "unknown")
        b = buckets[k]
        b["n"] += 1
        b["views"] += int(r["views"])
        b["saves"] += int(r["saves"])
        b["shares"] += int(r["shares"])
        b["comments"] += int(r["comments"])
        b["clicks"] += int(r["link_clicks"])
        b["signups"] += int(r["qualified_signups"])
        b["completion_sum"] += float(r["completion_rate"])

    out = []
    for (plat, fmt, val), b in sorted(buckets.items(), key=lambda kv: (-kv[1]["signups"], -kv[1]["saves"], -kv[1]["views"])):
        views = b["views"]
        n = b["n"]
        out.append({
            "platform": plat,
            "format": fmt,
            key_field: val,
            "sample_size": n,
            "views": views,
            "avg_completion": round(b["completion_sum"] / max(1, n), 3),
            "save_rate": round(b["saves"] / max(1, views), 4) if views else 0.0,
            "signups": b["signups"],
            "low_sample_warning": (n < 5 or views < 500),
        })
    return out[:12]


def build_grokbot_brief(brand_id: str = "paperbond", days: int = 14, db_path: Path | None = None, today: date | None = None) -> dict:
    """Emit a token-efficient strategic brief (< 700 tokens) for Grokbot's weekly batch planning."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with db.connect(db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT m.*, e.format, e.template, e.hook_type
                FROM metrics m
                JOIN episodes e ON e.id = m.episode_id
                WHERE e.brand_id = ? AND m.captured_at >= ?
                """,
                (brand_id, cutoff),
            ).fetchall()
        ]

    recent = db.recent_episodes(brand_id, limit=10, db_path=db_path)
    active_exps = db.list_experiments(brand_id, status="active", db_path=db_path)[:5]
    learnings = db.list_learning_notes(brand_id, limit=5, db_path=db_path)

    return {
        "brand": brand_id,
        "window_days": days,
        "exam_window": taiwan_exam_hint(today),
        "budget_hint": {
            "template_mode_pct": 70,
            "creative_mode_pct": 30,
            "weekly_target": {"short_videos": 7, "carousels": 3},
        },
        "recent_episodes": [
            {"id": e["id"], "tpl": e["template"], "hook": e["hook_type"], "qa": e["qa_passed"]}
            for e in recent
        ],
        "perf_by_hook_type": _group_perf(rows, "hook_type"),
        "perf_by_template": _group_perf(rows, "template"),
        "active_experiments": [
            {"id": x["id"], "var": x["variable"], "hyp": x["hypothesis"][:80], "ctrl": x["control_val"], "test": x["variant_val"]}
            for x in active_exps
        ],
        "recent_learnings": [
            {"wk": l["week"], "topic": l["topic"], "tips": l["takeaways"][:2]}
            for l in learnings
        ],
        "rules_reminder": [
            "NEVER post via Meta browser/cookies; only Postiz/official API or export bundle.",
            "No fabricated stats/percentages, no guaranteed scores, no unapproved pricing/credentials.",
            "Optimize qualified signups & saves; treat sample_size < 5 or views < 500 as directional only.",
        ],
    }


def sync_postiz_metrics(adapter, db_path: Path | None = None) -> dict:
    """Best-effort live sync from Postiz /analytics/post/{id} for scheduled/published posts."""
    synced = 0
    errors: list[str] = []
    with db.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM publications WHERE adapter='postiz' AND remote_post_id != '' AND status IN ('scheduled','published')"
        ).fetchall()
    headers = adapter._headers()
    for r in rows:
        pid = r["remote_post_id"]
        try:
            resp = adapter.session.get(f"{adapter.base_url}/analytics/post/{pid}", headers=headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            # Map common metric keys defensively without inventing missing values
            vals = data if isinstance(data, dict) else {}
            db.record_metric(
                episode_id=r["episode_id"],
                platform=r["platform"],
                views=int(vals.get("views") or vals.get("impressions") or 0),
                likes=int(vals.get("likes") or 0),
                comments=int(vals.get("comments") or 0),
                saves=int(vals.get("saves") or 0),
                shares=int(vals.get("shares") or 0),
                link_clicks=int(vals.get("clicks") or 0),
                source="postiz_api",
                db_path=db_path,
            )
            synced += 1
        except Exception as exc:
            errors.append(f"{r['episode_id']}/{r['platform']}: {exc}")
    return {"synced": synced, "errors": errors[:10]}

