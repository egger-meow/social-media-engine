from pathlib import Path

import numpy as np

from sme.audio.asr import compare_transcript, verify_audio
from sme.audio.mix import mix_master
from sme.audio.sfx import cached_sfx, make_sfx
from sme.audio.tts import synthesize
from sme.qa.media import measure_audio


def test_procedural_sfx_non_silent_and_cached(tmp_path: Path):
    for name in ("whoosh", "whoosh_soft", "tick", "tick_soft", "chime", "stamp", "pop"):
        sig = make_sfx(name)
        assert sig.ndim == 1 and len(sig) > 500
        assert float(np.max(np.abs(sig))) > 0.05
    c1 = cached_sfx("chime", tmp_path)
    assert (tmp_path / "sfx" / "chime.wav").exists()
    c2 = cached_sfx("chime", tmp_path)
    assert np.allclose(c1, c2, atol=1e-3)


def test_asr_compare_critical_tokens():
    ok = compare_transcript("答案是 B，waking up。", "答案是 B waking up")
    assert ok["passed"] and ok["similarity"] >= 0.82

    bad_word = compare_transcript("答案是 B，waking up。", "答案是 B wake up")
    assert not bad_word["passed"]
    assert "waking" in bad_word["missing_critical"]

    bad_num = compare_transcript("給自己 5 秒，挑戰 2026 會考。", "給自己 3 秒挑戰 2025 會考")
    assert not bad_num["passed"]
    assert "5" in bad_num["missing_critical"] or "2026" in bad_num["missing_critical"]


def test_silent_tts_cache_and_unverified_asr(tmp_path: Path):
    cfg = {"tts": {"provider": "silent"}, "asr": {"enabled": True, "model": "small"}}
    t1 = synthesize("測試旁白內容", cfg, tmp_path)
    assert not t1["cached"] and t1["synthetic_silence"]
    t2 = synthesize("測試旁白內容", cfg, tmp_path)
    assert t2["cached"]
    asr = verify_audio(Path(t1["path"]), "測試旁白內容", cfg, synthetic_silence=True)
    assert not asr["verified"] and asr["status"] == "unverified_silent"


def test_mix_master_hits_lufs_and_clean_tail(tmp_path: Path):
    cfg = {"audio": {"target_lufs": -16.0, "lufs_tolerance": 1.0, "music_dir": str(tmp_path / "none")}}
    out_wav = tmp_path / "master.wav"
    res = mix_master([], [(0.1, "whoosh"), (1.2, "tick"), (2.2, "chime")], 4.0, out_wav, cfg, tmp_path, is_silent_tts=True)
    assert res["normalized"]
    qa = measure_audio(out_wav, target_lufs=-16.0, tol=1.0)
    assert qa["lufs_ok"], qa
    assert qa["clip_ok"], qa
    assert qa["tail_ok"], qa
