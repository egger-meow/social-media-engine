"""ASR back-transcription verification (faster-whisper) comparing critical words, numbers, and sentence coverage."""
from __future__ import annotations

import difflib
from functools import lru_cache
from opencc import OpenCC
from collections import Counter
from ..locks import exclusive
import hashlib
import json
import re
from pathlib import Path

_PUNCT_RE = re.compile(r"[\s，。！？；：、,.!?;:\"'「」『』（）()\[\]\-—–_/]+")
_CRITICAL_NUM = re.compile(r"\d+(?:\.\d+)?%?")
_CRITICAL_ENG = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

_WHISPER_MODELS: dict[str, object] = {}


@lru_cache(maxsize=1)
def _converter():
    return OpenCC("t2s")


def normalize_text(s: str) -> str:
    return _PUNCT_RE.sub("", _converter().convert(s or "").lower())


def extract_critical_tokens(s: str) -> list[str]:
    clean = s or ""
    nums = _CRITICAL_NUM.findall(clean)
    eng = [w.lower() for w in _CRITICAL_ENG.findall(clean)]
    seen: list[str] = []
    for tok in nums + eng:
        if tok not in seen:
            seen.append(tok)
    return seen


def compare_transcript(expected_subtitle: str, actual_transcript: str, min_similarity: float = 0.82) -> dict:
    exp_n = normalize_text(expected_subtitle)
    act_n = normalize_text(actual_transcript)
    if not exp_n:
        return {"passed": True, "similarity": 1.0, "missing_critical": [], "expected": expected_subtitle, "actual": actual_transcript}
    sim = difflib.SequenceMatcher(None, exp_n, act_n).ratio()
    def tokens(text):
        return re.findall(r"[a-z]+(?:'[a-z]+)?|[0-9]+(?:[.][0-9]+)?%?", text.lower())
    expected = tokens(expected_subtitle)
    actual = tokens(actual_transcript)
    missing = list((Counter(expected) - Counter(actual)).elements())
    passed = sim >= min_similarity and expected == actual
    return {
        "passed": passed,
        "similarity": round(sim, 3),
        "min_similarity": min_similarity,
        "missing_critical": missing,
        "critical_sequence_match": expected == actual,
        "expected": expected_subtitle,
        "actual": actual_transcript,
    }


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:20]


def verify_audio(wav_path: Path, expected_subtitle: str, cfg: dict, cache_dir: Path | None = None, synthetic_silence: bool = False) -> dict:
    if synthetic_silence:
        return {"status": "unverified_silent", "verified": False, "passed": False, "reason": "silent_placeholder_tts"}
    asr_cfg = cfg.get("asr", {})
    if not asr_cfg.get("enabled", True):
        return {"status": "disabled", "verified": False, "passed": False, "reason": "asr_disabled_in_config"}
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        return {"status": "skipped_missing_dep", "verified": False, "passed": False, "reason": "faster-whisper not installed"}

    model_name = asr_cfg.get("model", "small")
    min_sim = float(asr_cfg.get("min_similarity", 0.82))
    digest = _file_sha(wav_path)
    language = asr_cfg.get("language", "zh")
    variant = hashlib.sha256(json.dumps([model_name, language, 2]).encode()).hexdigest()[:16]
    cache_file = (cache_dir / "asr" / f"{digest}_{variant}.json") if cache_dir else None
    transcript = None
    if cache_file and cache_file.exists():
        try:
            transcript = json.loads(cache_file.read_text("utf-8"))["transcript"]
        except (ValueError, TypeError, KeyError):
            pass
    if not isinstance(transcript, str):
        if model_name not in _WHISPER_MODELS:
            _WHISPER_MODELS[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8",
                                                       local_files_only=asr_cfg.get("local_only", False))
        model = _WHISPER_MODELS[model_name]
        segments, _ = model.transcribe(str(wav_path), language=language, beam_size=3, vad_filter=True)
        transcript = "".join(seg.text for seg in segments).strip()
        if cache_file:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with exclusive(cache_file.with_suffix(".lock")):
                tmp = cache_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({"transcript": transcript}, ensure_ascii=False), "utf-8")
                tmp.replace(cache_file)

    cmp_res = compare_transcript(expected_subtitle, transcript, min_similarity=min_sim)
    return {
        "status": "pass" if cmp_res["passed"] else "fail",
        "verified": cmp_res["passed"],
        **cmp_res,
    }
