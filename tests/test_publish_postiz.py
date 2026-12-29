import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from sme import config, db
from sme.evidence import fingerprint
from sme.captions import generate_captions
from sme.policy import PolicyViolation
from sme.publish.base import reconcile_failed
from sme.publish.export import ExportAdapter
from sme.publish.postiz import PostizAdapter


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "state" / "engine.sqlite3")
    monkeypatch.setattr(db.config, "DB_PATH", tmp_path / "state" / "engine.sqlite3")
    media_dir = tmp_path / "out" / "c1" / "ep1"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "video.mp4").write_bytes(b"fake-mp4")
    (media_dir / "cover.png").write_bytes(b"fake-png")
    ep = {"id": "ep1", "format": "short_video", "template": "quiz_challenge", "hook": {"type": "trap", "text": "這題有陷阱"}}
    brand = config.load_brand("paperbond")
    cap = generate_captions(ep, "c1", brand, ["instagram", "youtube", "tiktok", "x", "threads", "facebook"])
    return media_dir, ep, brand, cap


def test_export_adapter_writes_bundle(tmp_path: Path, monkeypatch):
    media_dir, ep, brand, cap = _setup_env(tmp_path, monkeypatch)
    exp = ExportAdapter()
    qa = {"passed": True, "narration_verified": False}
    res = exp.publish_item(
        campaign_id="c1", ep=ep, media_dir=media_dir, qa_report=qa,
        platform="instagram", caption=cap["instagram"], scheduled_utc="2026-12-29T12:30:00Z",
    )
    assert res["status"] == "exported"
    ed = Path(res["export_dir"])
    assert (ed / "video.mp4").exists()
    assert (ed / "captions" / "instagram.txt").exists()
    assert (ed / "SCHEDULE.md").exists()
    assert "utm_source=instagram" in (ed / "captions" / "instagram.txt").read_text("utf-8")


def test_postiz_fails_closed_when_disabled_or_unverified(tmp_path: Path, monkeypatch):
    media_dir, ep, brand, cap = _setup_env(tmp_path, monkeypatch)
    cfg = {"publishing": {"enabled": False, "require_narration_verified": True, "postiz": {"integrations": {"instagram": "ig1"}}}}
    ad = PostizAdapter(cfg)
    with pytest.raises(PolicyViolation):
        ad.publish_item(campaign_id="c1", ep=ep, media_dir=media_dir, qa_report={"passed": True, "narration_verified": True}, platform="instagram", caption=cap["instagram"], scheduled_utc="2026-12-29T12:30:00Z")

    cfg["publishing"]["enabled"] = True
    monkeypatch.setenv("POSTIZ_API_KEY", "test-key")
    ad2 = PostizAdapter(cfg)
    with pytest.raises(PolicyViolation):
        ad2.publish_item(campaign_id="c1", ep=ep, media_dir=media_dir, qa_report={"passed": True, "narration_verified": False}, platform="instagram", caption=cap["instagram"], scheduled_utc="2026-12-29T12:30:00Z")


def test_postiz_payload_auth_and_reconcile(tmp_path: Path, monkeypatch):
    media_dir, ep, brand, cap = _setup_env(tmp_path, monkeypatch)
    qa = {"passed": True, "narration_verified": True, "evidence": fingerprint("c1", ep, media_dir)}
    (media_dir / "qa_report.json").write_text(json.dumps(qa), "utf-8")
    monkeypatch.setenv("SME_ROLE", "publisher")
    monkeypatch.setenv("POSTIZ_API_KEY", "raw-secret-key")

    sess = MagicMock()
    sess.get.return_value.status_code = 200
    sess.get.return_value.json.return_value = [
        {"identifier": p, "id": i, "disabled": False, "refreshNeeded": False}
        for p, i in (("instagram", "ig-1"), ("tiktok", "tt-1"), ("threads", "th"), ("facebook", "fb"))
    ]
    up_resp = MagicMock()
    up_resp.json.return_value = {"id": "m1", "path": "https://uploads.postiz.com/v.mp4", "status": "ready"}
    up_resp.raise_for_status = MagicMock()
    post_resp = MagicMock()
    post_resp.json.return_value = [{"postId": "p123", "integration": "ig-1"}]
    post_resp.raise_for_status = MagicMock()
    sess.post.side_effect = [up_resp, post_resp]

    cfg = {
        "publishing": {
            "enabled": True,
            "require_narration_verified": True,
            "postiz": {"base_url": "https://api.postiz.com/public/v1", "integrations": {"instagram": "ig-1", "tiktok": "tt-1"}},
        }
    }
    ad = PostizAdapter(cfg, session=sess)
    r = ad.publish_item(
        campaign_id="c1", ep=ep, media_dir=media_dir,
        qa_report=qa,
        platform="instagram", caption=cap["instagram"],
        scheduled_utc="2026-12-29T12:30:00Z", mode="draft",
    )
    assert r["status"] == "draft" and r["remote_post_id"] == "p123"
    # Verify raw Authorization header (NO Bearer prefix!)
    post_call = sess.post.call_args_list[1]
    assert post_call.kwargs["headers"]["Authorization"] == "raw-secret-key"
    body = post_call.kwargs["json"]
    assert body["type"] == "draft"
    assert body["posts"][0]["settings"] == {"__type": "instagram", "post_type": "post"}
    assert body["posts"][0]["value"][0]["image"][0]["thumbnailTimestamp"] == 1500

    # Duplicate call is idempotently skipped
    r_dup = ad.publish_item(
        campaign_id="c1", ep=ep, media_dir=media_dir,
        qa_report=qa,
        platform="instagram", caption=cap["instagram"],
        scheduled_utc="2026-12-29T12:30:00Z", mode="draft",
    )
    assert r_dup["status"] == "skipped_duplicate"

    args = dict(campaign_id="c1", ep=ep, media_dir=media_dir, qa_report=qa,
                platform="tiktok", caption=cap["tiktok"], scheduled_utc="2026-12-29T12:30:00Z")
    sess.post.side_effect = [TimeoutError("upload failed")]
    assert ad.publish_item(**args)["status"] == "failed"
    with db.connect() as conn:
        conn.execute("UPDATE publications SET next_retry_at='' WHERE status='failed'")
    post_resp.json.return_value[0]["integration"] = "tt-1"
    sess.post.side_effect = [up_resp, post_resp]
    retried = reconcile_failed(ad, {"campaign_id": "c1", "episodes": [ep]}, brand, tmp_path / "out", mode="draft")
    assert len(retried) == 1 and retried[0]["status"] == "draft"

    for pl, response in [("threads", TimeoutError()), ("facebook", MagicMock(json=lambda: [{}]))]:
        ad.integrations[pl] = {"threads": "th", "facebook": "fb"}[pl]
        args.update(platform=pl, caption=cap[pl])
        sess.post.side_effect = [up_resp, response]
        assert ad.publish_item(**args)["status"] == "unknown"
        with pytest.raises(PolicyViolation):
            ad.publish_item(**args, force=True)
        assert not db.list_retryable_publications()
    (media_dir / "video.mp4").write_bytes(b"replaced")
    with pytest.raises(PolicyViolation, match="stale"):
        ad.publish_item(**args)
