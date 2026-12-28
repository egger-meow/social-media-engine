import copy
import json
from pathlib import Path

from sme.validate import validate_campaign

EX = Path(__file__).resolve().parent.parent / "examples" / "campaign.json"


def _load_example():
    return json.loads(EX.read_text("utf-8"))


def test_example_campaign_valid():
    res = validate_campaign(_load_example())
    assert res["passed"], f"errors: {res['errors']}"
    assert len(res["episode_summaries"]) == 7


def test_rejects_guaranteed_score_and_fearmongering():
    c = _load_example()
    c["episodes"][0]["hook"]["text"] = "再不補就來不及，保證A++！"
    res = validate_campaign(c)
    assert not res["passed"]
    assert any("forbidden" in e for e in res["errors"])


def test_rejects_uncited_percentage_claim():
    c = _load_example()
    c["episodes"][0]["hook"]["text"] = "90% 國中生都答錯這題"
    res = validate_campaign(c)
    assert not res["passed"]
    assert any("unverified numeric" in e for e in res["errors"])


def test_rejects_unapproved_pricing_and_credentials():
    c = _load_example()
    c["episodes"][4]["caption_summary"] = "首扣 NT$299，創作者陽明交大背景"
    res = validate_campaign(c)
    assert not res["passed"]
    assert any("pricing" in e for e in res["errors"])
    assert any("founder_credentials" in e for e in res["errors"])

    c2 = copy.deepcopy(c)
    c2["episodes"][4]["owner_approved_claims"] = ["pricing", "founder_credentials"]
    res2 = validate_campaign(c2)
    assert res2["passed"], res2["errors"]


def test_rejects_bad_quiz_bounds_and_duplicate_word():
    c = _load_example()
    c["episodes"][0]["question"]["answer_index"] = 9
    c["episodes"][0]["question"]["prompt"] = "She is is used to ____ early."
    res = validate_campaign(c)
    assert not res["passed"]
    assert any("out of range" in e for e in res["errors"])
    assert any("duplicate adjacent" in e for e in res["errors"])


def test_rejects_missing_testimonial_consent():
    c = _load_example()
    c["episodes"][2]["caption_summary"] = "媽媽說孩子讀完超喜歡"
    res = validate_campaign(c)
    assert not res["passed"]
    assert any("testimonial" in e for e in res["errors"])
