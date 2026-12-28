import json
from datetime import date
from pathlib import Path

from sme import config, db
from sme.analytics.engine import build_grokbot_brief, import_metrics, taiwan_exam_hint


def test_taiwan_exam_hints():
    assert "會考" in taiwan_exam_hint(date(2026, 4, 20))["phase"]
    assert "暑假" in taiwan_exam_hint(date(2026, 7, 15))["phase"]
    assert "第三次段考" in taiwan_exam_hint(date(2026, 12, 28))["phase"]


def test_metrics_experiments_learnings_and_compact_brief(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "state" / "engine.sqlite3"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    db.upsert_episode(
        episode_id="ep_a", campaign_id="c1", brand_id="paperbond",
        fmt="short_video", template="quiz_challenge", hook_id="h002", hook_type="trap",
        digest="abc", qa_passed=True, narration_verified=True, output_dir="/tmp/ep_a", db_path=db_path,
    )
    csv_path = tmp_path / "m.csv"
    csv_path.write_text(
        "episode_id,platform,views,completion_rate,saves,shares,qualified_signups\n"
        "ep_a,instagram,240,0.62,18,5,2\n",
        "utf-8",
    )
    imp = import_metrics(csv_path, db_path=db_path)
    assert imp["imported"] == 1

    db.upsert_experiment(
        exp_id="exp1", brand_id="paperbond", hypothesis="Trap hooks lift saves",
        variable="hook_type", control_val="challenge", variant_val="trap", db_path=db_path,
    )
    db.add_learning_note(
        brand_id="paperbond", week="2026-W52", topic="Open loops",
        source_url="https://example.com", takeaways=["Start with conflict in 0-2s", "Delay answer 5s"],
        db_path=db_path,
    )
    brief = build_grokbot_brief("paperbond", days=30, db_path=db_path, today=date(2026, 12, 28))
    assert brief["perf_by_hook_type"][0]["low_sample_warning"] is True
    assert brief["active_experiments"][0]["id"] == "exp1"
    assert len(brief["recent_learnings"]) == 1
    serialized = json.dumps(brief, ensure_ascii=False)
    assert len(serialized) < 4000
