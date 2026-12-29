import json
from pathlib import Path

import pytest
from sme import config, db
from sme.policy import PolicyViolation
from sme.publish.base import build_schedule_plan
from sme.publish.postiz import PostizAdapter
from sme.studio import build
from sme.validate import validate_campaign


def example():
    return json.loads(Path("examples/campaign.json").read_text())


def test_studio_without_render(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUT", tmp_path)
    c = example()
    c["episodes"] = c["episodes"][:1]
    c["episodes"][0]["caption_summary"] = "<script>alert(1)</script>"
    page = Path(build(c)["review"])
    assert len(list(page.parent.glob("*/opening-*.jpg"))) == 3
    assert "&lt;script&gt;" in page.read_text()
    assert not list(tmp_path.rglob("*.mp4"))


def test_schedule_formats():
    plan = build_schedule_plan(example(), config.load_brand("paperbond"))
    assert sum(len(s["platforms"]) for s in plan) == 38
    assert set(plan[-1]["platforms"]) == {"instagram", "threads", "facebook", "tiktok"}


def test_spoken_claim_and_ids():
    c = example()
    c["episodes"][0]["voice"]["hook"]["say"] = "保證進步"
    assert not validate_campaign(c)["passed"]
    c = example()
    c["campaign_id"] = "../bad"
    assert not validate_campaign(c)["passed"]


def test_no_meta_endpoint():
    with pytest.raises(PolicyViolation):
        PostizAdapter({"publishing": {"postiz": {"base_url": "https://www.instagram.com"}}})


def test_reserve_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "db")
    args = ("ep", "instagram", "postiz", "draft", "", "hash")
    assert db.reserve_post(*args)
    assert not db.reserve_post(*args)


def test_pick_invalidates_old_review_and_syncs_voice(tmp_path, monkeypatch):
    import engine
    monkeypatch.setattr(config, "OUT", tmp_path)
    path = tmp_path / "selected.json"
    assert engine.main(["pick", "examples/campaign.json", "ep02_mistake_agree", "agree_b", str(path)]) == 0
    ep = json.loads(path.read_text())["episodes"][1]
    assert ep["hook"]["id"] == "agree_b"
    assert ep["voice"]["hook"]["say"] == "I am agree.只能刪一個字。"
    assert engine.main(["qa", str(path)]) == 1
    assert engine.main(["publish", str(path), "--adapter", "postiz"]) == 2
