import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import engine
from sme import config, db
from sme.analytics.engine import build_grokbot_brief, import_metrics, sync_postiz_metrics
from sme.audio.asr import compare_transcript
from sme.audio.tts import effective_tts, synthesize
from sme.evidence import fingerprint
from sme.operations import backup, doctor, queue
from sme.policy import PolicyViolation
from sme.publish.postiz import PostizAdapter, check_schedule


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "state.db")
    monkeypatch.setattr(config, "OUT", tmp_path / "out")
    monkeypatch.delenv("SME_ROLE", raising=False)
    monkeypatch.delenv("POSTIZ_API_KEY", raising=False)


@pytest.mark.parametrize(("old", "new"), [("B", "D"), ("5", "15"), ("is", "isn't"),
                                         ("A B", "B A"), ("teach", "teacher")])
def test_critical_tokens(old, new):
    prefix = "請仔細聽接下來這句話，這題要選的答案是 "
    assert not compare_transcript(prefix + old, prefix + new)["passed"]


def test_corrupt_audio_and_environment_voice(tmp_path, monkeypatch):
    args = ("現在試試看", {"tts": {"provider": "silent"}}, tmp_path)
    with ThreadPoolExecutor(4) as workers:
        results = list(workers.map(lambda _: synthesize(*args), range(4)))
    assert sum(not r["cached"] for r in results) == 1
    path = Path(results[0]["path"])
    path.write_bytes(b"incomplete")
    assert not synthesize(*args)["cached"]
    path.with_suffix(".json").write_text("{")
    assert not synthesize(*args)["cached"]
    cfg = {"tts": {"provider": "cartesia"}}
    monkeypatch.setenv("CARTESIA_VOICE_ID", "a")
    old = effective_tts(cfg)
    monkeypatch.setenv("CARTESIA_VOICE_ID", "b")
    assert old != effective_tts(cfg)


def test_reservation_race_and_backup(tmp_path):
    db.init_db()
    def reserve(_):
        return db.reserve_post("ep1", "threads", "postiz", "draft", "", "a")
    with ThreadPoolExecutor(6) as workers:
        assert sum(workers.map(reserve, range(15))) == 1
    assert queue()["counts"] == {"sending": 1}
    path = tmp_path / "backup.sqlite3"
    assert backup(path)["integrity"] == "ok"
    assert db.get_publication("ep1", "threads", "postiz", path)["status"] == "sending"
    with pytest.raises(FileExistsError):
        backup(path)


def test_latest_snapshot_and_atomic_import(tmp_path):
    db.upsert_episode(episode_id="ep1", campaign_id="c", brand_id="paperbond",
                      fmt="short_video", template="quiz", hook_id="q", hook_type="challenge",
                      digest="a", qa_passed=True, narration_verified=True, output_dir="")
    file = tmp_path / "snap.json"
    base = {"episode_id": "ep1", "platform": "threads"}
    file.write_text(json.dumps([dict(base, views=100, saves=5, qualified_signups=1),
                                dict(base, views=250, saves=10), dict(base, views=250)]))
    import_metrics(file)
    row = build_grokbot_brief()["perf_by_hook_type"][0]
    assert row["views"] == 250 and row["sample_size"] == 1
    assert row["signups"] == 1 and row["avg_completion"] is None
    assert row["save_rate"] == 0.04
    file.write_text(json.dumps([dict(base, views=900), dict(base, completion_rate=78)]))
    with pytest.raises(ValueError):
        import_metrics(file)
    assert build_grokbot_brief()["perf_by_hook_type"][0] == row


def test_unsupported_sync_never_invents_zeroes():
    db.upsert_publication(episode_id="ep", platform="youtube", adapter="postiz",
                          mode="now", status="submitted", remote_post_id="remote")
    adapter = MagicMock()
    adapter.session.get.return_value.json.return_value = [{"unknown": 2}]
    assert sync_postiz_metrics(adapter)["errors"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 0


def test_creative_isolation_and_final_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("POSTIZ_API_KEY", "private-value")
    session = MagicMock()
    ad = PostizAdapter({}, session)
    with pytest.raises(PolicyViolation):
        ad.list_integrations()
    report = doctor()
    assert report["local_issues"] and "private-value" not in json.dumps(report)
    monkeypatch.setenv("SME_ROLE", "publisher")
    p = tmp_path / "video.mp4"
    p.write_bytes(b"original")
    digest = fingerprint("a", {}, tmp_path)["assets"]["video.mp4"]
    p.write_bytes(b"changed")
    with pytest.raises(PolicyViolation):
        ad.upload_file(p, expected=digest)
    assert not session.mock_calls


def test_expired_schedule_and_carousel_gap(tmp_path):
    with pytest.raises(PolicyViolation):
        check_schedule("schedule", "2001-01-01T12:00:00Z")
    (tmp_path / "slide_01.png").write_bytes(b"slide")
    with pytest.raises(PolicyViolation):
        fingerprint("a", {"format": "carousel", "slides": [{}, {}]}, tmp_path)


def test_bad_input_is_json(capsys, tmp_path):
    p = tmp_path / "broken.json"
    p.write_text("{")
    assert engine.main(["validate", str(p), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "JSONDecodeError"


def test_postiz_dry_run_no_reservation(tmp_path, monkeypatch, capsys):
    from sme.evidence import seal
    camp = json.loads(Path("examples/campaign.json").read_text())
    ep = camp["episodes"][-1]
    camp.update(episodes=[ep], platforms=["instagram"])
    file = tmp_path / "camp.json"
    file.write_text(json.dumps(camp))
    folder = config.OUT / camp["campaign_id"] / ep["id"]
    folder.mkdir(parents=True)
    for i in range(len(ep["slides"])):
        (folder / f"slide_{i+1:02}.png").write_bytes(b"fixture")
    seal(camp["campaign_id"], ep, folder, {"passed": True, "narration_verified": True}, "x")
    cfg = {"publishing": {"enabled": True, "postiz": {"integrations": {"instagram": "ig"}}}}
    monkeypatch.setattr(config, "settings", lambda: cfg)
    monkeypatch.setenv("SME_ROLE", "publisher")
    monkeypatch.setenv("POSTIZ_API_KEY", "fixture")
    monkeypatch.setattr("requests.Session.request", lambda *a, **kw: pytest.fail("unexpected network"))
    assert engine.main(["publish", str(file), "--adapter", "postiz", "--json", "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["targets"] == 1
    assert queue()["counts"] == {}


def test_week_schedule_and_collisions():
    from sme.publish.base import build_schedule_plan
    c = json.loads(Path("examples/campaign.json").read_text())
    brand = config.load_brand("paperbond")
    c["episodes"][-1].update(day_offset=0, time_local="12:30")
    plan = build_schedule_plan(c, brand, start_date="2027-01-04")
    assert plan[-1]["scheduled_utc"] == "2027-01-04T04:30:00Z"
    c["episodes"][-1]["time_local"] = "20:30"
    with pytest.raises(PolicyViolation, match="collision"):
        build_schedule_plan(c, brand)


def test_no_stale_contact_sheet(tmp_path, monkeypatch):
    from sme.qa.contact_sheet import make_contact_sheet
    out = tmp_path / "contact_sheet.png"
    out.write_bytes(b"old")
    monkeypatch.setattr("subprocess.run", lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="incomplete"):
        make_contact_sheet(tmp_path / "missing.mp4", out, 10)
    assert not out.exists()
