"""Analytics aggregator, CSV/JSON metrics importer, Taiwan exam calendar hints, and compact Grokbot brief."""
from __future__ import annotations

import csv
import json
import math
from zoneinfo import ZoneInfo
from ..policy import SUPPORTED_PLATFORMS
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import db
from .growth import attribution, evaluate


def taiwan_exam_hint(today: date | None = None) -> dict:
    """Return current Taiwan junior-high academic calendar phase for timely exam_sprint topics."""
    d = today or datetime.now(ZoneInfo("Asia/Taipei")).date()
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


FIELDS = ("views", "avg_watch_s", "completion_rate", "likes", "comments",
          "saves", "shares", "link_clicks", "qualified_signups")


def _snapshot(conn, r, default_source):
    eid, plat = r.get("episode_id"), r.get("platform")
    if not isinstance(eid, str) or not eid.strip() or plat not in SUPPORTED_PLATFORMS:
        raise ValueError("missing episode or unsupported platform")
    stamp = datetime.fromisoformat(r.get("captured_at") or db.now_iso())
    if stamp.utcoffset() is None:
        raise ValueError("metric timestamp requires timezone")
    values = {}
    for field in FIELDS:
        value = r.get(field)
        if value is None or value == "":
            continue
        num = float(value)
        if isinstance(value, bool) or not math.isfinite(num) or num < 0:
            raise ValueError(f"invalid {field}")
        if field == "completion_rate" and num > 1:
            raise ValueError("completion_rate must be 0..1")
        if field not in ("avg_watch_s", "completion_rate"):
            if not num.is_integer() or num >= 2**63:
                raise ValueError(f"invalid count: {field}")
            num = int(num)
        values[field] = num
    if not values:
        raise ValueError("no recognized metrics")
    # Only column names from the static allowlist are interpolated.
    cols = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    cursor = conn.execute(
        f"INSERT INTO metrics (episode_id, platform, source, captured_at, {cols}) "
        f"VALUES (?, ?, ?, ?, {placeholders})",
        (eid.strip(), plat, default_source,
         stamp.astimezone(timezone.utc).isoformat(), *values.values()))
    conn.execute("INSERT INTO metric_fields VALUES (?, ?)", (cursor.lastrowid, json.dumps(list(values))))


def import_metrics(path: Path, db_path: Path | None = None) -> dict:
    """Import real metrics from CSV or JSON. Never invents values."""
    count = 0
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text("utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("metrics", [rows])
    elif path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    else:
        raise ValueError(f"unsupported metrics file format: {path.suffix} (use .json or .csv)")

    if not isinstance(rows, list):
        raise ValueError("expected metric rows")
    with db.connect(db_path) as conn:
        for index, r in enumerate(rows, 1):
            if not isinstance(r, dict):
                raise ValueError(f"invalid row {index}")
            try:
                _snapshot(conn, r, path.name)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"invalid metrics row {index}: {exc}") from exc
            count += 1
    return {"imported": count, "source": str(path)}


def _group_perf(rows: list[dict], key_field: str) -> list[dict]:
    buckets = defaultdict(list)
    for row in rows:
        key = row["platform"], row["format"], row.get(key_field) or "unknown"
        buckets[key].append(row)
    out = []
    for (platform, fmt, val), group in buckets.items():
        views = [r["views"] for r in group if "views" in r]
        completions = [r["completion_rate"] for r in group if "completion_rate" in r]
        signups = [r["qualified_signups"] for r in group if "qualified_signups" in r]
        paired = [r for r in group if "saves" in r and r.get("views")]
        base = sum(r["views"] for r in paired)
        out.append({
            "platform": platform, "format": fmt, key_field: val, "sample_size": len(group),
            "views": sum(views) if views else None,
            "avg_completion": round(sum(completions) / len(completions), 3) if completions else None,
            "save_rate": round(sum(r["saves"] for r in paired) / base, 4) if base else None,
            "signups": sum(signups) if signups else None,
            "low_sample_warning": len(views) < 5 or sum(views) < 500,
        })
    out.sort(key=lambda r: (r["signups"] or 0, r["save_rate"] or 0, r["views"] or 0), reverse=True)
    return out[:12]


def build_grokbot_brief(brand_id: str = "paperbond", days: int = 14, db_path: Path | None = None, today: date | None = None) -> dict:
    """Emit bounded observations for Grokbot's weekly batch planning."""
    if not 1 <= days <= 3650:
        raise ValueError("days must be 1..3650")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with db.connect(db_path) as conn:
        snapshots = conn.execute("""
            SELECT m.*, e.format, e.template, e.hook_type, f.fields
            FROM metrics m JOIN episodes e ON e.id = m.episode_id
            LEFT JOIN metric_fields f ON f.metric_id = m.id
            WHERE e.brand_id = ? AND julianday(m.captured_at) >= julianday(?)
            ORDER BY julianday(m.captured_at) DESC, m.id DESC
        """, (brand_id, cutoff))
        latest = {}
        paired = {}
        for r in snapshots:
            key = r["episode_id"], r["platform"]
            entry = latest.setdefault(key, {k: r[k] for k in ("platform", "format", "template", "hook_type")})
            fields = json.loads(r["fields"]) if r["fields"] else FIELDS
            # Experiments need a single observation with both counts explicitly reported.
            # Legacy rows cannot distinguish missing signups from a measured zero.
            if r["fields"] and {"views", "qualified_signups"} <= set(fields):
                paired.setdefault(key, {k: r[k] for k in ("views", "qualified_signups")})
            for field in fields:
                entry.setdefault(field, r[field])
        rows = list(latest.values())
        outcomes = attribution(conn, brand_id, cutoff)
        active_exps = db.list_experiments(brand_id, status="active", db_path=db_path)[:5]
        for exp in active_exps:
            exp["results"] = evaluate(conn, exp, paired)

    recent = db.recent_episodes(brand_id, limit=10, db_path=db_path)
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
        "attributed_events": {
            "totals": {k: sum(r[k] for r in outcomes) if outcomes else None
                       for k in ("signups", "first_payments", "refunded_twd", "net_twd")},
            "top": outcomes[:3],
        },
        "active_experiments": [
            {"id": x["id"], "var": x["variable"], "hyp": x["hypothesis"][:80], "ctrl": x["control_val"],
             "test": x["variant_val"], "results": x["results"]}
            for x in active_exps
        ],
        "recent_learnings": [
            {"wk": l["week"], "topic": l["topic"][:80], "tips": [s[:100] for s in l["takeaways"][:2]],
             "apply": l["applied_to"][:120], "source": l["source_url"][:250]}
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
            "SELECT * FROM publications WHERE adapter='postiz' AND remote_post_id != '' AND status IN ('scheduled','published','submitted')"
        ).fetchall()
    headers = adapter._headers()
    for r in rows:
        pid = r["remote_post_id"]
        try:
            resp = adapter.session.get(f"{adapter.base_url}/analytics/post/{pid}", headers=headers, timeout=30, allow_redirects=False)
            resp.raise_for_status()
            data = resp.json()
            # Map common metric keys defensively without inventing missing values
            vals = data if isinstance(data, dict) else {}
            row = {k: vals[k] for k in FIELDS if k in vals}
            if "clicks" in vals:
                row.setdefault("link_clicks", vals["clicks"])
            with db.connect(db_path) as conn:
                _snapshot(conn, dict(row, episode_id=r["episode_id"], platform=r["platform"]), "postiz_api")
            synced += 1
        except Exception as exc:
            errors.append(f"{r['episode_id']}/{r['platform']}: {type(exc).__name__}")
    return {"synced": synced, "errors": errors[:10]}

