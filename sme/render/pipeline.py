"""End-to-end deterministic episode render pipeline with content-hash caching."""
from __future__ import annotations

import json
import hashlib
import subprocess
from pathlib import Path

from PIL import Image

from .. import config, db, __version__
from ..evidence import seal, verify
from ..policy import PolicyViolation
from ..audio.asr import verify_audio
from ..audio.mix import mix_master
from ..audio.tts import synthesize, effective_tts
from ..locks import exclusive
from ..qa.gate import run_qa
from .hyperframes import render_hyperframes, _cli
from .posts import render_carousel, render_cover
from .stage import Stage, split_subtitle, subtitle_at
from .templates import build_scenes
from .text import Brand


def _render_scene_frame(st: Stage, sc, t: float, dur: float, gt: float, total: float, chunks: list[str], tts_dur: float, chrome_cache: dict) -> Image.Image:
    frame = st.background(sc.bg)
    st.boxes.clear()
    sc.draw(frame, t, dur, st, sc)
    st.chrome(frame, sc.bg, gt, total, chrome_cache)
    if sc.show_sub and chunks:
        sub_txt, sub_op = subtitle_at(chunks, t, 0.12, max(0.8, tts_dur))
        if sub_txt:
            st.draw_subtitle(frame, sub_txt, sc.bg == "dark", sub_op, chrome_cache)
    return frame


def render_episode(
    ep: dict,
    campaign_id: str,
    brand_id: str | None = None,
    *,
    force: bool = False,
    subtitles: bool = True,
) -> dict:
    import re
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value) for value in (campaign_id, ep["id"])):
        raise PolicyViolation("invalid render id")
    with exclusive(config.OUT / campaign_id / ep["id"] / ".render.lock"):
        return _render(ep, campaign_id, brand_id, force, subtitles)


def _demo_hash(ep):
    if ep.get("template") == "product_showcase" and ep.get("demo_video"):
        with Path(ep["demo_video"]).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()


def _render(ep, campaign_id, brand_id, force, subtitles):
    cfg = config.settings()
    config.ensure_dirs()
    b_id = brand_id or "paperbond"
    brand = Brand(b_id)
    fmt = ep.get("format", "short_video")
    tpl = ep.get("template", "")
    eid = ep["id"]
    out_dir = config.OUT / campaign_id / eid
    kinetic = tpl == "hyperframes" and Path(ep["project_dir"]).resolve() == (
        config.ROOT / "templates/hyperframes/paperbond-kinetic").resolve()

    digest = db.content_hash({
        "episode": ep,
        "brand_id": b_id,
        "tts": effective_tts(cfg), "asr": cfg["asr"],
        "brand": {k: v for k, v in brand.raw.items() if k not in ("claims", "hooks", "_dir")},
        "render": cfg["render"],
        "audio": cfg["audio"],
        "subtitles": subtitles,
        "engine_ver": __version__,
        "demo": _demo_hash(ep),
        "composition": ([(Path(ep["project_dir"]) / "index.html").read_text("utf-8"), _cli()]
                        if kinetic else None),
    })

    existing = db.get_episode(eid)
    hook = ep.get("hook") or {}
    if existing:
        with db.connect() as conn:
            db.check_identity(conn, eid, campaign_id, b_id, fmt, tpl, hook.get("id", ""), hook.get("type", ""))
    qa_path = out_dir / "qa_report.json"
    if (tpl != "hyperframes" or kinetic) and not force and existing and existing["content_hash"] == digest and qa_path.exists():
        try:
            qa = json.loads(qa_path.read_text("utf-8"))
            verify(campaign_id, ep, out_dir, qa)
        except (PolicyViolation, ValueError):
            qa = {}
        if (qa.get("passed") is True and qa.get("render_key") == digest
                and all((out_dir / name).is_file() for name in ("contact_sheet.png", "cover.png"))):
            return {"episode_id": eid, "cached": True, "output_dir": str(out_dir), "qa": qa}

    out_dir.mkdir(parents=True, exist_ok=True)
    qa_path.unlink(missing_ok=True)
    for old in out_dir.glob("slide_*.png"):
        old.unlink()
    # ---------------- Carousel path ----------------
    if fmt == "carousel":
        res = render_carousel(brand, ep, out_dir)
        qa = {
            "episode_id": eid,
            "format": "carousel",
            "passed": bool(res["passed"]),
            "narration_verified": True,  # no spoken audio in static carousel
            "slides": res["slides"],
            "cover": res["cover"],
            "contact_sheet": res["contact_sheet"],
            "checks": [{"name": "fonts", "status": "pass" if res["font_check"]["passed"] else "fail", "detail": res["font_check"]}],
        }
        seal(campaign_id, ep, out_dir, qa, digest)
        db.upsert_episode(
            episode_id=eid, campaign_id=campaign_id, brand_id=b_id,
            fmt=fmt, template=tpl, hook_id=hook.get("id", ""), hook_type=hook.get("type", ""),
            digest=digest, qa_passed=qa["passed"], narration_verified=True,
            output_dir=str(out_dir), meta={"slide_count": res["slide_count"]},
        )
        return {"episode_id": eid, "cached": False, "output_dir": str(out_dir), "qa": qa}

    # ---------------- HyperFrames Creative Mode path ----------------
    if tpl == "hyperframes":
        tts_meta = None
        asr_results: list[dict] = []
        audio_wav = None
        is_silent = True
        voice_txt = (ep.get("voice") or {}).get("full", "")
        if isinstance(voice_txt, dict):
            say, show = voice_txt.get("say", ""), voice_txt.get("show", "")
        else:
            say, show = str(voice_txt), str(voice_txt)
        if say.strip():
            tts_meta = synthesize(say, cfg, config.CACHE)
            is_silent = bool(tts_meta["synthetic_silence"])
            asr = verify_audio(Path(tts_meta["path"]), say, cfg, config.CACHE, is_silent)
            asr_results.append({"scene": "full", "has_speech": True, **asr})
            dur = max(float(ep.get("duration_s", 15.0)), tts_meta["duration"] + 0.6)
            audio_wav = out_dir / "master.wav"
            mix_master([{"path": tts_meta["path"], "start": 0.25}], [(0.0, "whoosh")], dur, audio_wav, cfg, config.CACHE, is_silent)
        else:
            dur = float(ep.get("duration_s", 15.0))
            audio_wav = out_dir / "master.wav"
            mix_master([], [(0.0, "whoosh")], dur, audio_wav, cfg, config.CACHE, True)

        mp4 = render_hyperframes({**ep, "duration_s": dur}, out_dir, cfg, audio_wav=audio_wav,
                                 subtitles=subtitles)
        render_cover(brand, ep, out_dir / "cover.png", out_dir / "cover_4x5.png")
        qa = run_qa(ep, mp4, out_dir, brand.raw, [], asr_results, cfg)
        qa["layout_checked"] = bool(_cli())
        if not qa["layout_checked"]:
            qa["checks"].append({"name": "hyperframes_layout", "status": "warn"})
        seal(campaign_id, ep, out_dir, qa, digest)
        db.upsert_episode(
            episode_id=eid, campaign_id=campaign_id, brand_id=b_id,
            fmt=fmt, template=tpl, hook_id=hook.get("id", ""), hook_type=hook.get("type", ""),
            digest=digest, qa_passed=qa["passed"], narration_verified=qa["narration_verified"],
            output_dir=str(out_dir), meta={"duration_s": qa["spec"]["duration_s"]},
        )
        return {"episode_id": eid, "cached": False, "output_dir": str(out_dir), "qa": qa}

    # ---------------- Standard 5-template Pillow Motion Pipeline ----------------
    rc = cfg.get("render", {})
    width = int(rc.get("width", 1080))
    height = int(rc.get("height", 1920))
    fps = int(rc.get("fps", 30))

    st = Stage(brand, width=width, height=height, subtitles=subtitles)
    scenes = build_scenes(st, ep, brand.raw)

    # 1. Pre-render scene assets + synthesize TTS + run ASR verification
    scene_tracks: list[dict] = []
    asr_results = []
    sfx_events: list[tuple[float, str]] = []
    scene_durs: list[float] = []
    scene_tts_durs: list[float] = []
    scene_chunks: list[list[str]] = []
    any_silent = False
    cursor = 0.0

    for i, sc in enumerate(scenes):
        if sc.setup:
            sc.setup(st, sc)
        if sc.narration.strip():
            tm = synthesize(sc.narration, cfg, config.CACHE)
            any_silent = any_silent or bool(tm["synthetic_silence"])
            t_dur = float(tm["duration"])
            scene_tracks.append({"path": tm["path"], "start": cursor + 0.14})
            asr = verify_audio(Path(tm["path"]), sc.narration, cfg, config.CACHE, bool(tm["synthetic_silence"]))
            asr_results.append({"scene": sc.name, "has_speech": True, **asr})
        else:
            t_dur = 0.0
            asr_results.append({"scene": sc.name, "has_speech": False, "verified": True, "status": "no_speech"})

        if sc.fixed_dur is not None:
            dur = max(float(sc.fixed_dur), t_dur + 0.35)
        else:
            dur = max(float(sc.min_dur), t_dur + 0.55)
        if i == len(scenes) - 1:
            dur += 0.35  # clean ending buffer so audio tail fades smoothly

        for local_t, name in sc.sfx:
            sfx_events.append((cursor + local_t, name))

        scene_durs.append(dur)
        scene_tts_durs.append(t_dur)
        scene_chunks.append(split_subtitle(sc.subtitle) if sc.show_sub and sc.subtitle else [])
        cursor += dur

    total_dur = cursor
    master_wav = out_dir / "master.wav"
    mix_master(scene_tracks, sfx_events, total_dur, master_wav, cfg, config.CACHE, is_silent_tts=any_silent)

    # 2. Stream frames with smooth 0.22s crossfades directly to FFmpeg
    mp4 = out_dir / "video.mp4"
    xfade_s = 0.22
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-i", str(master_wav),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-crf", str(rc.get("crf", 18)), "-preset", str(rc.get("preset", "medium")),
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    chrome_cache: dict = {}
    safe_violations: list[dict] = []
    seen_viol: set[tuple] = set()
    scene_starts: list[float] = []
    acc = 0.0
    for d in scene_durs:
        scene_starts.append(acc)
        acc += d

    sample_timestamps = [round(min(total_dur - 0.3, s + d * 0.62), 2) for s, d in zip(scene_starts, scene_durs)]
    total_frames = int(round(total_dur * fps))

    for fi in range(total_frames):
        gt = fi / fps
        # Locate active scene
        s_idx = 0
        for j, st_t in enumerate(scene_starts):
            if gt >= st_t:
                s_idx = j
            else:
                break
        sc = scenes[s_idx]
        lt = gt - scene_starts[s_idx]
        sd = scene_durs[s_idx]

        frame = _render_scene_frame(st, sc, lt, sd, gt, total_dur, scene_chunks[s_idx], scene_tts_durs[s_idx], chrome_cache)

        # Audit settled frames for safe-zone & subtitle collisions
        if lt > 1.0 and lt < sd - 0.25:
            for v in st.audit():
                key = (sc.name, v["tag"], v.get("reason", ""))
                if key not in seen_viol:
                    seen_viol.add(key)
                    safe_violations.append({"scene": sc.name, **v})

        # Smooth crossfade into next scene
        if s_idx < len(scenes) - 1 and lt >= sd - xfade_s:
            alpha = max(0.0, min(1.0, (lt - (sd - xfade_s)) / xfade_s))
            n_idx = s_idx + 1
            n_sc = scenes[n_idx]
            n_frame = _render_scene_frame(st, n_sc, max(0.0, lt - sd + xfade_s), scene_durs[n_idx], gt, total_dur, scene_chunks[n_idx], scene_tts_durs[n_idx], chrome_cache)
            frame = Image.blend(frame, n_frame, alpha)

        proc.stdin.write(frame.convert("RGB").tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"FFmpeg encoding failed for episode {eid}")

    # 3. Render cover (9:16 + 4:5 grid crop)
    render_cover(brand, ep, out_dir / "cover.png", out_dir / "cover_4x5.png")

    # 4. Run full automated QA gate
    qa = run_qa(ep, mp4, out_dir, brand.raw, safe_violations, asr_results, cfg, timestamps=sample_timestamps)

    seal(campaign_id, ep, out_dir, qa, digest)
    db.upsert_episode(
        episode_id=eid,
        campaign_id=campaign_id,
        brand_id=b_id,
        fmt=fmt,
        template=tpl,
        hook_id=hook.get("id", ""),
        hook_type=hook.get("type", ""),
        digest=digest,
        qa_passed=qa["passed"],
        narration_verified=qa["narration_verified"],
        output_dir=str(out_dir),
        meta={"duration_s": qa["spec"]["duration_s"], "lufs": qa["audio"].get("lufs")},
    )
    return {"episode_id": eid, "cached": False, "output_dir": str(out_dir), "qa": qa}
