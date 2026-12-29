"""Only aggregate attributed, de-identified events. Never estimate missing outcomes."""
import json
import re
import subprocess
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .. import config, db
from ..policy import SUPPORTED_PLATFORMS


def product_check(repo):
    evidence = config.load_brand("paperbond")["claims"]["implementation_evidence"]

    def git(*args):
        return subprocess.run(["git", "-C", str(repo.resolve()), *args], check=True,
                              capture_output=True, encoding="utf-8").stdout.strip()

    paths = [*evidence["files"], *evidence.get("watch", [])]
    head = git("rev-parse", "HEAD")
    changed = git("diff", "--no-ext-diff", "--name-only", evidence["commit"], "--", *paths)
    new = git("ls-files", "--others", "--exclude-standard", "--", *paths)
    missing = [p for p in evidence["files"] if not (repo / p).exists()]
    changes = sorted(set(changed.splitlines() + new.splitlines() + missing))
    return {"passed": not changes, "baseline": evidence["commit"], "head": head,
            "review_required": changes, "reviewer": evidence["reviewer"],
            "production_checked": False}


def _rows(path):
    rows = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty JSON array")
    return rows


def research(path, brand):
    rows = _rows(path)
    if len(rows) > 20:
        raise ValueError("at most 20 research records per batch")
    added = 0
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for r in rows:
            if not isinstance(r, dict) or not isinstance(r.get("url"), str):
                raise ValueError("expected a research record with a URL")
            url = urlsplit(r["url"])
            tips = r["takeaways"]
            if (url.scheme != "https" or not url.hostname or url.username or url.password
                    or not isinstance(tips, list) or not 1 <= len(tips) <= 3
                    or r["kind"] not in {"course", "competitor", "platform"}
                    or not all(isinstance(x, str) and x.strip() and len(x) <= 160
                               for x in [r["topic"], r["apply"], *tips])):
                raise ValueError("invalid source or research note")
            datetime.strptime(r["week"] + "-1", "%G-W%V-%u")
            topic = r["kind"] + " / " + r["topic"]
            values = (brand, topic, r["url"], json.dumps(tips, ensure_ascii=False), r["apply"])
            if not conn.execute("""SELECT 1 FROM learning_notes WHERE brand_id=? AND topic=?
                    AND source_url=? AND takeaways_json=? AND applied_to=?""", values).fetchone():
                conn.execute("""INSERT INTO learning_notes
                    (brand_id,topic,source_url,takeaways_json,applied_to,week,created_at)
                    VALUES (?,?,?,?,?,?,?)""", (*values, r["week"], db.now_iso()))
                added += 1
    return {"added": added, "duplicates": len(rows) - added}


def _event(conn, r):
    fields = {"event_id", "kind", "occurred_at", "utm_source", "utm_medium",
              "utm_campaign", "utm_content", "amount_twd", "payment_id"}
    if not isinstance(r, dict) or r.keys() - fields:
        raise ValueError("unexpected fields")
    event_id, kind, platform = r["event_id"], r["kind"], r["utm_source"]
    if (not re.fullmatch("[A-Za-z0-9_-]{1,96}", event_id)
            or platform not in SUPPORTED_PLATFORMS or r["utm_medium"] != "organic_social"):
        raise ValueError("invalid event ID or UTM")
    stamp = datetime.fromisoformat(r["occurred_at"])
    if stamp.utcoffset() is None or stamp > datetime.now(timezone.utc):
        raise ValueError("timestamp must include timezone and cannot be in the future")
    timestamp = stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    # Use the full content value. An underscore may be part of either ID.
    matches = conn.execute("""SELECT id FROM episodes WHERE campaign_id=? AND
        id || CASE WHEN hook_type='' THEN '' ELSE '_' || hook_type END = ?""",
        (r["utm_campaign"], r["utm_content"])).fetchall()
    if len(matches) != 1:
        raise ValueError("unknown or ambiguous campaign/content")
    eid = matches[0][0]
    amount = r.get("amount_twd", 0)
    payment = r.get("payment_id")
    if (type(amount) is not int or not 0 <= amount < 2**31
            or kind not in ("qualified_signup", "first_payment", "refund")
            or (amount == 0) != (kind == "qualified_signup")
            or (kind == "refund") != (payment is not None)):
        raise ValueError("invalid conversion type, amount or refund reference")
    values = (event_id, eid, platform, kind, amount, payment, timestamp)
    previous = conn.execute("SELECT * FROM conversions WHERE event_id=?", (event_id,)).fetchone()
    if previous:
        if tuple(previous) != values:
            raise ValueError("conflicting event ID")
        return 0
    if payment is not None:
        original = conn.execute("""SELECT amount_twd FROM conversions WHERE event_id=?
            AND kind='first_payment' AND episode_id=? AND platform=? AND occurred_at<=?""",
            (payment, eid, platform, timestamp)).fetchone()
        refunded = conn.execute("SELECT COALESCE(SUM(amount_twd),0) FROM conversions WHERE payment_id=?",
                                (payment,)).fetchone()[0]
        if not original or refunded + amount > original[0]:
            raise ValueError("unmatched or excessive refund")
    conn.execute("INSERT INTO conversions VALUES (?,?,?,?,?,?,?)", values)
    return 1


def import_conversions(path):
    rows = _rows(path)
    added = 0
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for i, row in enumerate(rows, 1):
            try:
                added += _event(conn, row)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"invalid conversion row {i}, check fields, UTM and duplicate IDs") from exc
    return {"added": added, "duplicates": len(rows) - added}


def attribution(conn, brand, cutoff):
    rows = conn.execute("""SELECT c.platform, e.campaign_id, e.id AS episode_id, e.hook_id,
        SUM(kind='qualified_signup') AS signups, SUM(kind='first_payment') AS first_payments,
        SUM(CASE WHEN kind='refund' THEN amount_twd ELSE 0 END) AS refunded_twd,
        SUM(CASE WHEN kind='refund' THEN -amount_twd ELSE amount_twd END) AS net_twd
        FROM conversions c JOIN episodes e ON e.id=c.episode_id
        WHERE e.brand_id=? AND julianday(c.occurred_at)>=julianday(?)
        GROUP BY c.platform, e.id ORDER BY net_twd DESC, signups DESC, e.id, c.platform""", (brand, cutoff))
    return [dict(r) for r in rows]


def assign(exp_id, brand, episodes):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exp = conn.execute("SELECT * FROM experiments WHERE id=? AND brand_id=? AND status='active'",
                           (exp_id, brand)).fetchone()
        if not exp or exp["variable"] not in {"hook_type", "hook_id", "template"}:
            raise ValueError("active hook_type, hook_id or template experiment required")
        for eid in episodes:
            ep = conn.execute("SELECT * FROM episodes WHERE id=? AND brand_id=? AND qa_passed=1",
                              (eid, brand)).fetchone()
            if not ep or ep["format"] != exp["format"]:
                raise ValueError("missing, failed or incompatible episode")
            value = ep[exp["variable"]]
            if value not in (exp["control_val"], exp["variant_val"]):
                raise ValueError("episode does not match either experiment arm")
            arm = "control" if value == exp["control_val"] else "variant"
            conn.execute("INSERT OR IGNORE INTO experiment_members VALUES(?,?,?)", (exp_id, eid, arm))
    return {"experiment": exp_id, "assigned": sorted(set(episodes))}


def evaluate(conn, exp, latest):
    members = dict(conn.execute("SELECT episode_id,arm FROM experiment_members WHERE experiment_id=?",
                                (exp["id"],)))
    platforms = ([exp["platform"]] if exp["platform"] != "all" else
                 sorted({p for eid, p in latest if eid in members}))
    results = []
    for platform in platforms:
        result = {"platform": platform, "action": "collect"}
        for arm in ("control", "variant"):
            paired = [latest[eid, platform] for eid, a in members.items() if a == arm
                      and latest.get((eid, platform), {}).get("views", 0) > 0
                      and "qualified_signups" in latest[eid, platform]]
            views = sum(r["views"] for r in paired)
            signups = sum(r["qualified_signups"] for r in paired)
            result[arm] = {"n": len(paired), "views": views, "signups": signups if paired else None,
                           "per_1000": round(1000 * signups / views, 3) if views else None}
        a, b = result["control"], result["variant"]
        if all(x["n"] >= max(5, exp["min_sample_size"]) and x["views"] >= 500 for x in (a, b)):
            delta = b["signups"] * a["views"] - a["signups"] * b["views"]
            result["action"] = "retest_variant" if delta > 0 else "retest_control" if delta < 0 else "tie"
        results.append(result)
    return results


def compact_brief(brief):
    """A short first read. Keep sample limits visible and never imply a winner."""
    experiments = []
    for exp in brief["active_experiments"]:
        actions = {r["platform"]: r["action"] for r in exp["results"]}
        experiments.append({"id": exp["id"][:64], "next": actions or "collect"})
    return {
        "days": brief["window_days"], "focus": brief["exam_window"]["focus"],
        "recent_hooks": [r["hook"][:48] for r in brief["recent_episodes"][:5]],
        "qualified_signals": [
            {**{k: r[k] for k in ("platform", "format", "sample_size", "signups", "low_sample_warning")},
             "hook_type": r["hook_type"][:48]}
            for r in brief["perf_by_hook_type"] if r["signups"] is not None
        ][:3],
        "attributed_events": brief["attributed_events"]["totals"],
        "experiments": experiments,
        "ideas": [r["apply"] for r in brief["recent_learnings"] if r["apply"]][:3],
    }
