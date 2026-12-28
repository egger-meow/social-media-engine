"""Unified QA gate runner producing qa_report.json and blocking publication on failure."""
from __future__ import annotations

import json
from pathlib import Path

from ..validate import collect_visible_texts
from .contact_sheet import make_contact_sheet
from .fonts import check_glyphs
from .media import measure_audio, probe_video


def run_qa(
    ep: dict,
    mp4_path: Path,
    out_dir: Path,
    brand: dict,
    safe_violations: list[dict],
    asr_results: list[dict],
    cfg: dict,
    timestamps: list[float] | None = None,
) -> dict:
    spec = probe_video(mp4_path)
    audio_cfg = cfg.get("audio", {})
    audio = measure_audio(mp4_path, float(audio_cfg.get("target_lufs", -16.0)), float(audio_cfg.get("lufs_tolerance", 1.0)))
    vis = collect_visible_texts(ep) + ["紙屬英文 PaperBond", "0123456789%→•"]
    fonts = check_glyphs(brand, vis)
    cs_path = make_contact_sheet(mp4_path, out_dir / "contact_sheet.png", spec["duration_s"], timestamps=timestamps, safe_zone=brand.get("safe_zone"))

    # ASR: narration_verified is True ONLY if every spoken scene actually ran & passed ASR
    spoken = [a for a in asr_results if a.get("has_speech", True)]
    if spoken and all(a.get("verified") for a in spoken):
        narration_verified = True
        asr_status = "pass"
    elif any(a.get("status") == "fail" for a in spoken):
        narration_verified = False
        asr_status = "fail"
    else:
        narration_verified = False
        asr_status = spoken[0].get("status", "unverified") if spoken else "unverified"

    checks = [
        {"name": "spec", "status": "pass" if spec["passed"] else "fail", "detail": spec},
        {"name": "audio_lufs", "status": "pass" if audio.get("lufs_ok") else "fail", "detail": audio.get("lufs")},
        {"name": "audio_clipping", "status": "pass" if audio.get("clip_ok") else "fail", "detail": audio.get("true_peak_dbtp")},
        {"name": "audio_tail", "status": "pass" if audio.get("tail_ok") else "fail", "detail": audio.get("tail_rms_dbfs")},
        {"name": "safe_zone", "status": "pass" if not safe_violations else "fail", "detail": safe_violations[:10]},
        {"name": "fonts", "status": "pass" if fonts["passed"] else "fail", "detail": fonts},
        {"name": "asr", "status": "pass" if asr_status == "pass" else ("fail" if asr_status == "fail" else "warn"), "detail": {"state": asr_status, "scenes": asr_results}},
    ]
    passed = all(c["status"] != "fail" for c in checks)

    report = {
        "episode_id": ep.get("id", ""),
        "passed": passed,
        "narration_verified": narration_verified,
        "video": str(mp4_path),
        "contact_sheet": str(cs_path),
        "spec": spec,
        "audio": audio,
        "safe_zone_violations": len(safe_violations),
        "missing_glyphs": fonts["missing_count"],
        "checks": checks,
    }
    (out_dir / "qa_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return report
