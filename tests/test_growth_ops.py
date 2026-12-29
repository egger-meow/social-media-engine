"""Synthetic observations and local files only. No real accounts or students."""
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import engine
from sme import config, db
from sme.analytics.engine import build_grokbot_brief, import_metrics
from sme.analytics.growth import assign, compact_brief, import_conversions, product_check, research
from sme.audio.asr import compare_transcript
from sme.policy import PolicyViolation
from sme.publish.postiz import PostizAdapter
from sme.render.hyperframes import compose_kinetic
from sme.render.product_demo import demo_origin
from sme.validate import validate_campaign


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "db.sqlite3")
    monkeypatch.setattr(config, "OUT", tmp_path / "out")
    monkeypatch.setattr(config, "CACHE", tmp_path / "cache")
    monkeypatch.setenv("SME_ROLE", "creative")
    for key in ["POSTIZ_API_KEY", "POSTIZ_API_KEY_FILE"]:
        monkeypatch.delenv(key, raising=False)


def write(tmp_path, rows):
    path = tmp_path / "records.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def episode(eid="reading_1", hook="parent_question", qa=True):
    db.upsert_episode(episode_id=eid, campaign_id="weekly", brand_id="paperbond",
                      fmt="short_video", template="quiz_challenge", hook_id="h", hook_type=hook,
                      digest="abc", qa_passed=qa, narration_verified=True, output_dir="")


def event(key, kind="qualified_signup", **kwargs):
    return dict(event_id=key, kind=kind, occurred_at=datetime.now(timezone.utc).isoformat(),
                utm_medium="organic_social", utm_source="instagram", utm_campaign="weekly",
                utm_content="reading_1_parent_question", **kwargs)


def test_ledger_refunds_replay_and_freeze(tmp_path):
    episode()
    rows = [event("s"), event("p", "first_payment", amount_twd=100),
            event("r", "refund", amount_twd=20, payment_id="p")]
    batch = write(tmp_path, rows)
    assert import_conversions(batch)["added"] == 3
    assert import_conversions(batch)["duplicates"] == 3
    for invalid in [dict(rows[1], amount_twd=101), event("extra", "refund", amount_twd=81, payment_id="p"),
                    dict(rows[2], event_id="r2", utm_source="facebook")]:
        with pytest.raises(ValueError):
            import_conversions(write(tmp_path, [invalid]))
    totals = compact_brief(build_grokbot_brief())["attributed_events"]
    assert totals == dict(first_payments=1, signups=1, net_twd=80, refunded_twd=20)
    with pytest.raises(ValueError, match="frozen"):
        episode(hook="new")


@pytest.mark.parametrize("changes", [
    {"email": "test@example.invalid"}, {"utm_medium": "ad"}, {"utm_campaign": "wrong"},
    {"occurred_at": "2024-01-01"}, {"amount_twd": True}, {"utm_content": "missing"},
    {"occurred_at": "2099-01-01T00:00:00Z"}, {"kind": "first_payment", "amount_twd": 0},
])
def test_bad_event_rolls_back_whole_batch(tmp_path, changes):
    episode()
    with pytest.raises(ValueError, match="row 2"):
        import_conversions(write(tmp_path, [event("a"), dict(event("b"), **changes)]))
    assert build_grokbot_brief()["attributed_events"]["totals"]["signups"] is None


def test_experiments_use_only_explicit_pairs_and_matching_platforms(tmp_path):
    db.upsert_experiment(exp_id="exp", brand_id="paperbond", hypothesis="test", variable="hook_type",
                         control_val="question", variant_val="cue")
    rows = []
    for hook in ["question", "cue"]:
        for i in range(5):
            eid = hook + str(i)
            episode(eid, hook)
            rows.append(dict(episode_id=eid, platform="youtube", views=100,
                             qualified_signups=int(hook == "cue")))
    episode("failed", "cue", qa=False)
    with pytest.raises(ValueError):
        assign("exp", "paperbond", ["cue0", "failed"])
    with db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM experiment_members").fetchall()
    assign("exp", "paperbond", [r["episode_id"] for r in rows])
    assign("exp", "paperbond", ["cue0"])
    other = dict(rows[-1], platform="facebook")
    partial = [dict(episode_id="cue4", platform="youtube", **v)
               for v in ({"views": 100}, {"qualified_signups": 1})]
    import_metrics(write(tmp_path, rows[:-1] * 2 + [other] + partial))
    def decisions():
        return compact_brief(build_grokbot_brief())["experiments"][0]["next"]
    assert decisions() == {"youtube": "collect", "facebook": "collect"}
    import_metrics(write(tmp_path, rows[-1:]))
    assert decisions() == {"youtube": "retest_variant", "facebook": "collect"}


def test_notes_deduplicate_and_feed_brief():
    path = Path("examples/research.json")
    count = len(json.loads(path.read_text("utf-8")))
    assert research(path, "paperbond")["added"] == count
    assert research(path, "paperbond")["duplicates"] == count
    assert len(compact_brief(build_grokbot_brief())["ideas"]) == 3


def test_product_check_reports_drift_without_claiming_availability(tmp_path, monkeypatch):
    evidence = {"commit": "a" * 40, "files": ["worker"], "reviewer": {"availability": "implementation_only"}}
    monkeypatch.setattr(config, "load_brand", lambda _: {"claims": {"implementation_evidence": evidence}})
    (tmp_path / "worker").mkdir()
    git = MagicMock()
    git.side_effect = [MagicMock(stdout=s) for s in ["b" * 40, "worker/review.ts", "worker/new.ts"]]
    monkeypatch.setattr("sme.analytics.growth.subprocess.run", git)
    report = product_check(tmp_path)
    assert report["review_required"] == ["worker/new.ts", "worker/review.ts"]
    assert not report["passed"] and not report["production_checked"]


def test_reviewer_preview_cannot_be_sent(tmp_path):
    campaign = json.loads(Path("examples/reviewer-preview.json").read_text("utf-8"))
    assert validate_campaign(campaign)["passed"]
    ep = campaign["episodes"][0]
    session = MagicMock()
    with pytest.raises(PolicyViolation, match="internal preview"):
        PostizAdapter(config.DEFAULT_SETTINGS, session=session).publish_item(
            campaign_id="demo", ep=ep, media_dir=tmp_path, qa_report={"passed": True},
            platform="instagram", caption={}, scheduled_utc="")
    assert not session.mock_calls
    for bad in (None, [], "reviewer", [{}]):
        ep["claim_ids"] = bad
        assert not validate_campaign(campaign)["passed"]


@pytest.mark.parametrize("update,state", [
    ({}, "ready"), ({"disabled": True}, "disabled_or_disconnected"),
    ({"refreshNeeded": True}, "disabled_or_disconnected"), ({"disabled": None}, "disabled_or_disconnected"),
    ({"identifier": "facebook"}, "provider_mismatch"), ({"id": "other"}, "missing_or_ambiguous")
])
def test_read_only_account_probe(monkeypatch, tmp_path, update, state):
    key = tmp_path / "key"
    key.write_text("test-only")
    monkeypatch.setenv("POSTIZ_API_KEY_FILE", str(key))
    session = MagicMock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.return_value = [dict(
        {"id": "ig-account", "identifier": "instagram", "disabled": False, "refreshNeeded": False}, **update)]
    adapter = PostizAdapter({"publishing": {"postiz": {"integrations": {"instagram": "ig-account"}}}},
                            session=session)
    with pytest.raises(PolicyViolation):
        adapter.check_accounts()
    session.get.assert_not_called()
    monkeypatch.setenv("SME_ROLE", "publisher")
    result = adapter.check_accounts()
    assert result["accounts"]["instagram"] == state
    assert result["passed"] == (state == "ready")
    assert "ig-account" not in str(result) and "test-only" not in str(result)
    assert session.get.call_args.kwargs["allow_redirects"] is False
    session.post.assert_not_called()


def test_cli_role_separation_and_paid_probe(monkeypatch, capsys):
    monkeypatch.setenv("POSTIZ_API_KEY", "test-secret")
    assert engine.main(["probe", "voice", "--json"]) != 0
    assert "test-secret" not in capsys.readouterr().out
    monkeypatch.setenv("SME_ROLE", "publisher")
    assert engine.main(["render", "examples/kinetic.json"]) != 0
    assert "cannot execute creative" in capsys.readouterr().out
    monkeypatch.delenv("POSTIZ_API_KEY")
    monkeypatch.setenv("SME_ROLE", "creative")
    monkeypatch.setattr(config, "settings", lambda: {"tts": {"provider": "cartesia"}, "asr": {"enabled": True}})
    assert engine.main(["probe", "voice", "--json"]) != 0
    assert "--allow-paid" in capsys.readouterr().out


def test_kinetic_escape_and_subtitles():
    ep = json.loads(Path("examples/kinetic.json").read_text("utf-8"))["episodes"][0]
    html = (Path(ep["project_dir"]) / "index.html").read_text("utf-8")
    ep["hint"] = "</p><script>alert()</script>"
    composed = compose_kinetic(ep, html)
    assert "&lt;script&gt;" in composed and '<div class="subtitle">' in composed
    assert '<div class="subtitle">' not in compose_kinetic(ep, html, False)


def test_public_routes_only():
    base = "https://paperbond.jjmowlab.com"
    assert demo_origin(base + "/sample")[0] == "https"
    assert demo_origin(base + "/#reviewer") == ("https", "paperbond.jjmowlab.com")
    for url in (base + "/desk", base + "/sample?token=test", base + "@example.com", base + "/#private",
                "http://paperbond.jjmowlab.com", "https://instagram.com/"):
        with pytest.raises(PolicyViolation):
            demo_origin(url)


def test_asr_normalizes_script_without_hiding_critical_errors():
    assert compare_transcript("請先讀完這個故事。", "请先读完这个故事")["passed"]
    assert not compare_transcript("請先讀第 2 題，答案是 B。", "请先读第 2 题，答案是 D。")["passed"]


def test_handoff_filters_files_and_checks_whole_batch(tmp_path):
    from sme.evidence import seal
    from sme.operations import handoff
    campaign = json.loads(Path("examples/kinetic.json").read_text("utf-8"))
    cid = campaign["campaign_id"]
    target = tmp_path / "bundle"
    for ep in campaign["episodes"]:
        directory = config.OUT / cid / ep["id"]
        directory.mkdir(parents=True)
        (directory / "video.mp4").write_bytes(b"test fixture")
        (directory / "extra.txt").write_text("do not copy")
        qa = {"passed": True, "narration_verified": True, "layout_checked": True}
        seal(cid, ep, directory, qa, "digest")
    (directory / "video.mp4").write_bytes(b"changed")
    with pytest.raises(PolicyViolation):
        handoff(campaign, target)
    assert not target.exists()
    (directory / "video.mp4").write_bytes(b"test fixture")
    assert handoff(campaign, target)["approved"] is False
    assert len(list(target.rglob("video.mp4"))) == 2
    assert not list(target.rglob("extra.txt"))
    with pytest.raises(FileExistsError):
        handoff(campaign, target)


def test_metrics_transfer_excludes_manual_rows_and_ids(tmp_path, monkeypatch):
    from sme.analytics.engine import _snapshot
    manual = dict(episode_id="test", platform="instagram", views=4, source="postiz_api")
    import_metrics(write(tmp_path, [manual]))
    with db.connect() as conn:
        _snapshot(conn, dict(manual, views=5, account_id="fixture"), "postiz_api")
    path = tmp_path / "transfer.json"
    command = ["metrics", "export", str(path), "--json"]
    assert engine.main(command) != 0 and not path.exists()
    monkeypatch.setenv("SME_ROLE", "publisher")
    assert engine.main(command) == 0
    row, = json.loads(path.read_text())
    assert set(row) == {"episode_id", "platform", "captured_at", "views"}
    assert row["views"] == 5
    assert engine.main(command) != 0
