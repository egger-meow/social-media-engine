import json
from pathlib import Path

from sme import config
from sme.render.pipeline import render_episode

EX = Path(__file__).resolve().parent.parent / "examples" / "campaign.json"


def test_render_video_and_carousel_with_cache(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config, "OUT", tmp_path / "out")
    monkeypatch.setattr(config, "CACHE", tmp_path / "cache")
    from sme import db
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "state" / "engine.sqlite3")

    camp = json.loads(EX.read_text("utf-8"))
    ep_vid = camp["episodes"][1]  # common_mistake (fast ~12-15s)
    r1 = render_episode(ep_vid, "test_camp", "paperbond")
    assert not r1["cached"]
    qa = r1["qa"]
    assert qa["passed"], qa
    assert not qa["narration_verified"]  # silent preview TTS must stay unverified
    assert Path(r1["output_dir"], "video.mp4").exists()
    assert Path(r1["output_dir"], "cover.png").exists()
    assert Path(r1["output_dir"], "cover_4x5.png").exists()
    assert Path(r1["output_dir"], "contact_sheet.png").exists()
    assert qa["spec"]["width"] == 1080 and qa["spec"]["height"] == 1920
    assert qa["audio"]["lufs_ok"] and qa["audio"]["tail_ok"]

    # Second render hits content-hash cache
    r2 = render_episode(ep_vid, "test_camp", "paperbond")
    assert r2["cached"]

    # Carousel render
    ep_car = camp["episodes"][5]
    rc = render_episode(ep_car, "test_camp", "paperbond")
    assert rc["qa"]["passed"]
    assert len(list(Path(rc["output_dir"]).glob("slide_*.png"))) == 5
