#!/usr/bin/env python3
"""PaperBond Social Media Engine CLI — compact JSON-friendly interface for Grokbot and operators."""
from __future__ import annotations

import argparse
import json
import os
import sys
import sqlite3
import subprocess
from pathlib import Path

from sme import config, db
from sme.analytics.engine import build_grokbot_brief, import_metrics, sync_postiz_metrics
from sme.policy import PolicyViolation, check_adapter
from sme.evidence import verify
from sme.publish.base import build_schedule_plan, reconcile_failed
from sme.publish.export import ExportAdapter
from sme.publish.postiz import PostizAdapter
from sme.render.pipeline import render_episode
from sme.render.product_demo import capture_demo
from sme.validate import validate_campaign


def _load_json(path: str) -> dict:
    return json.loads(Path(path).read_text("utf-8"))


def _emit(data: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_ops(args):
    from sme.operations import doctor, queue, backup
    if args.cmd == "handoff":
        from sme.operations import handoff
        result = handoff(_load_json(args.campaign), Path(args.destination))
    elif args.cmd == "product-check":
        from sme.analytics.growth import product_check
        result = product_check(Path(args.repo))
    elif args.cmd == "backup":
        result = backup(Path(args.destination))
    elif args.cmd == "queue":
        result = queue()
    else:
        result = doctor()
    _emit(result, args.json)
    return int(bool(result.get("local_issues")) or result.get("passed") is False)


def cmd_probe(args):
    cfg = config.settings()
    if args.probe == "accounts":
        result = PostizAdapter(cfg).check_accounts()
    else:
        from sme.audio.tts import synthesize
        from sme.audio.asr import verify_audio
        if cfg["tts"]["provider"] == "silent" or cfg["asr"].get("enabled") is not True:
            raise PolicyViolation("voice probe requires speech and enabled ASR")
        if cfg["tts"]["provider"] == "cartesia" and not args.allow_paid:
            raise PolicyViolation("Cartesia probe requires --allow-paid")
        if not args.text.strip() or len(args.text) > 120:
            raise ValueError("probe text must have 1 to 120 characters")
        track = synthesize(args.text, cfg, config.CACHE)
        check = verify_audio(Path(track["path"]), args.text, cfg, config.CACHE, track["synthetic_silence"])
        result = {"passed": check["verified"], "provider": track["provider"], "duration": track["duration"],
                  "cached": track["cached"], "path": track["path"], "asr": check}
    _emit(result, args.json)
    return int(not result["passed"])


def cmd_validate(args) -> int:
    camp = _load_json(args.campaign)
    res = validate_campaign(camp, brand_override=args.brand)
    _emit(res, args.json)
    return 0 if res["passed"] else 1


def cmd_render(args) -> int:
    camp = _load_json(args.campaign)
    val = validate_campaign(camp, brand_override=args.brand)
    if not val["passed"]:
        _emit({"passed": False, "stage": "validate", "errors": val["errors"]}, args.json)
        return 1
    cid = camp["campaign_id"]
    b_id = args.brand or camp.get("brand", "paperbond")
    only = set(args.only.split(",")) if args.only else None
    if only and not only.issubset({ep["id"] for ep in camp["episodes"]}):
        raise ValueError("unknown episode in --only")
    results = []
    all_ok = True
    for ep in camp["episodes"]:
        if only and ep["id"] not in only:
            continue
        r = render_episode(ep, cid, b_id, force=args.force, subtitles=not args.no_subtitles)
        qa = r["qa"]
        all_ok = all_ok and bool(qa.get("passed"))
        results.append({
            "episode_id": ep["id"],
            "cached": r["cached"],
            "passed": qa.get("passed"),
            "narration_verified": qa.get("narration_verified"),
            "format": qa.get("format", "short_video"),
            "duration_s": (qa.get("spec") or {}).get("duration_s"),
            "lufs": (qa.get("audio") or {}).get("lufs"),
            "safe_violations": qa.get("safe_zone_violations", 0),
            "output_dir": r["output_dir"],
        })
    _emit({"passed": all_ok, "campaign_id": cid, "rendered": results}, args.json)
    return 0 if all_ok else 1


def cmd_qa(args) -> int:
    camp = _load_json(args.campaign)
    validation = validate_campaign(camp, brand_override=args.brand)
    if not validation["passed"]:
        _emit(validation, args.json)
        return 1
    cid = camp["campaign_id"]
    items = []
    all_ok = True
    for ep in camp["episodes"]:
        qp = config.OUT / cid / ep["id"] / "qa_report.json"
        if not qp.exists():
            items.append({"episode_id": ep["id"], "passed": False, "error": "missing qa_report.json"})
            all_ok = False
            continue
        qa = json.loads(qp.read_text("utf-8"))
        verify(cid, ep, qp.parent, qa)
        all_ok = all_ok and bool(qa.get("passed"))
        items.append({
            "episode_id": ep["id"],
            "passed": qa.get("passed"),
            "narration_verified": qa.get("narration_verified"),
            "duration_s": (qa.get("spec") or {}).get("duration_s"),
            "lufs": (qa.get("audio") or {}).get("lufs"),
            "tail_rms_dbfs": (qa.get("audio") or {}).get("tail_rms_dbfs"),
            "safe_zone_violations": qa.get("safe_zone_violations", 0),
            "missing_glyphs": qa.get("missing_glyphs", 0),
        })
    _emit({"passed": all_ok, "campaign_id": cid, "episodes": items}, args.json)
    return 0 if all_ok else 1


def cmd_pick(args):
    from sme.studio import variant
    camp = _load_json(args.campaign)
    for idx, ep in enumerate(camp["episodes"]):
        if ep["id"] != args.episode:
            continue
        options = camp.get("openings", {}).get(args.episode, [])
        selected = [h for h in options if h.get("id") == args.hook]
        if len(selected) != 1:
            break
        candidate = variant(ep, selected[0])
        old = dict(ep["hook"])
        voice = (ep.get("voice") or {}).get("hook")
        if isinstance(voice, dict):
            old["say"] = voice.get("say", "")
        options[options.index(selected[0])] = old
        camp["episodes"][idx] = candidate
        result = validate_campaign(camp)
        if not result["passed"]:
            _emit(result, args.json)
            return 1
        with open(args.output, "x", encoding="utf-8") as dest:
            json.dump(camp, dest, ensure_ascii=False, indent=2)
        _emit({"saved": args.output, "render_required": args.episode}, args.json)
        return 0
    raise PolicyViolation("unknown episode or ambiguous hook id")


def cmd_studio(args):
    from sme.studio import build
    camp = _load_json(args.campaign)
    val = validate_campaign(camp)
    if not val["passed"]:
        _emit(val, args.json)
        return 1
    _emit(build(camp, args.start_date), args.json)
    return 0


def cmd_plan(args) -> int:
    camp = _load_json(args.campaign)
    validation = validate_campaign(camp, brand_override=args.brand)
    if not validation["passed"]:
        _emit(validation, args.json)
        return 1
    cfg = config.settings()
    b_id = args.brand or camp.get("brand", "paperbond")
    brand = config.load_brand(b_id)
    plats = args.platforms.split(",") if args.platforms else None
    pub = cfg.get("publishing") or {}
    plan = build_schedule_plan(
        camp, brand,
        start_date=args.start_date,
        platforms=plats,
        tz_name=cfg.get("timezone", "Asia/Taipei"),
        time_local=args.time or pub.get("default_time_local", "20:30"),
    )
    out = {"campaign_id": camp["campaign_id"], "timezone": cfg.get("timezone", "Asia/Taipei"), "count": len(plan), "schedule": plan}
    if args.save:
        p = Path(args.save)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")
    _emit(out, args.json)
    return 0


def _make_adapter(name: str, cfg: dict):
    if name == "export":
        return ExportAdapter()
    if name == "postiz":
        return PostizAdapter(cfg)
    raise PolicyViolation(f"unapproved adapter '{name}'")


def cmd_publish(args) -> int:
    cfg = config.settings()
    camp = _load_json(args.campaign)
    validation = validate_campaign(camp, brand_override=args.brand)
    if not validation["passed"]:
        _emit(validation, args.json)
        return 1
    b_id = args.brand or camp.get("brand", "paperbond")
    brand = config.load_brand(b_id)
    adapter_name = args.adapter or (cfg.get("publishing") or {}).get("adapter", "export")
    plats = args.platforms.split(",") if args.platforms else (camp.get("platforms") or ["instagram", "facebook", "threads", "youtube", "tiktok", "x"])
    check_adapter(adapter_name, plats)
    adapter = _make_adapter(adapter_name, cfg)
    mode = args.mode or (cfg.get("publishing") or {}).get("default_mode", "draft")
    plan = build_schedule_plan(camp, brand, start_date=args.start_date, platforms=plats, tz_name=cfg.get("timezone", "Asia/Taipei"), time_local=args.time or cfg["publishing"].get("default_time_local", "20:30"))
    ep_map = {e["id"]: e for e in camp["episodes"]}
    cid = camp["campaign_id"]

    if adapter_name == "postiz":
        # Check the entire selection before any network call.
        for slot in plan:
            ep = ep_map[slot["episode_id"]]
            directory = config.OUT / cid / ep["id"]
            path = directory / "qa_report.json"
            if not path.is_file() or not slot["platforms"]:
                raise PolicyViolation(f"{ep['id']}: missing render or unsupported targets")
            report = _load_json(str(path))
            for platform in slot["platforms"]:
                adapter.preflight(campaign_id=cid, ep=ep, media_dir=directory,
                                  qa_report=report, platform=platform,
                                  caption=slot["captions"][platform],
                                  scheduled_utc=slot["scheduled_utc"], mode=mode)
        if not args.dry_run:
            accounts = adapter.check_accounts([p for slot in plan for p in slot["platforms"]])
            if not accounts["passed"]:
                _emit(accounts, args.json)
                return 1
    if args.dry_run and adapter_name == "export":
        from sme.policy import check_publish_ready
        for slot in plan:
            ep = ep_map[slot["episode_id"]]
            directory = config.OUT / cid / ep["id"]
            if not slot["platforms"]:
                raise PolicyViolation("no supported targets")
            report = _load_json(str(directory / "qa_report.json"))
            check_publish_ready(report, require_narration_verified=False)
            verify(cid, ep, directory, report)
    if args.dry_run:
        _emit({"dry_run": True, "adapter": adapter_name, "mode": mode,
               "targets": sum(len(s["platforms"]) for s in plan)}, args.json)
        return 0
    results = []
    any_fail = False
    for slot in plan:
        ep = ep_map[slot["episode_id"]]
        media_dir = config.OUT / cid / ep["id"]
        qp = media_dir / "qa_report.json"
        if not qp.exists():
            results.append({"episode_id": ep["id"], "status": "skipped_unrendered"})
            any_fail = True
            continue
        qa_report = json.loads(qp.read_text("utf-8"))
        verify(cid, ep, media_dir, qa_report)
        if not slot["platforms"]:
            results.append({"episode_id": ep["id"], "status": "unsupported_format"})
            any_fail = True
        for pl in slot["platforms"]:
            r = adapter.publish_item(
                campaign_id=cid,
                ep=ep,
                media_dir=media_dir,
                qa_report=qa_report,
                platform=pl,
                caption=slot["captions"][pl],
                scheduled_utc=slot["scheduled_utc"],
                mode=mode,
                force=args.force,
            )
            results.append(r)
            if r.get("status") in ("failed", "unknown"):
                any_fail = True
    _emit({"passed": not any_fail, "adapter": adapter_name, "mode": mode, "results": results}, args.json)
    return 0 if not any_fail else 1


def cmd_reconcile(args) -> int:
    cfg = config.settings()
    camp = _load_json(args.campaign)
    validation = validate_campaign(camp, brand_override=args.brand)
    if not validation["passed"]:
        _emit(validation, args.json)
        return 1
    brand = config.load_brand(args.brand or camp.get("brand", "paperbond"))
    adapter_name = args.adapter or "postiz"
    check_adapter(adapter_name, ["instagram"])
    adapter = _make_adapter(adapter_name, cfg)
    res = reconcile_failed(adapter, camp, brand, config.OUT, mode=args.mode or "draft")
    _emit({"adapter": adapter_name, "retried": len(res), "results": res}, args.json)
    return int(any(r["status"] in ("failed", "unknown", "blocked") for r in res))


def cmd_brief(args) -> int:
    res = build_grokbot_brief(brand_id=args.brand, days=args.days)
    if args.compact:
        from sme.analytics.growth import compact_brief
        res = compact_brief(res)
    _emit(res, args.json)
    return 0


def cmd_metrics(args) -> int:
    if args.action == "conversions":
        from sme.analytics.growth import import_conversions
        _emit(import_conversions(Path(args.file)), args.json)
        return 0
    if args.action == "export":
        if os.getenv("SME_ROLE") != "publisher":
            raise PolicyViolation("Postiz metric export requires publisher role")
        from sme.analytics.engine import FIELDS
        with db.connect() as conn:
            records = conn.execute("""SELECT m.*, f.fields FROM metrics m JOIN metric_fields f
                ON f.metric_id=m.id WHERE m.source='postiz_api' ORDER BY m.id""")
            rows = [{k: r[k] for k in ["episode_id", "platform", "captured_at", *json.loads(r["fields"])]
                     if k in (*FIELDS, "episode_id", "platform", "captured_at")} for r in records]
        with open(args.file, "x", encoding="utf-8") as dest:
            json.dump(rows, dest)
        _emit({"exported": len(rows)}, args.json)
        return 0
    if args.action == "import":
        res = import_metrics(Path(args.file))
        _emit(res, args.json)
        return 0
    if args.action == "sync":
        cfg = config.settings()
        adapter = PostizAdapter(cfg)
        res = sync_postiz_metrics(adapter)
        _emit(res, args.json)
        return int(bool(res["errors"]))
    return 1


def cmd_experiment(args) -> int:
    if args.action == "assign":
        from sme.analytics.growth import assign
        _emit(assign(args.id, args.brand, args.episodes), args.json)
        return 0
    if args.action == "create":
        from sme.policy import SUPPORTED_PLATFORMS
        if (args.variable not in {"hook_id", "hook_type", "template"} or not args.control.strip()
                or not args.variant.strip() or args.control == args.variant or args.min_sample < 1
                or args.platform not in SUPPORTED_PLATFORMS | {"all"}
                or args.format not in ("short_video", "carousel")):
            raise ValueError("invalid experiment arms, format, sample or platform")
        if any(e["id"] == args.id for e in db.list_experiments()):
            raise ValueError("experiment ID already used")
        db.upsert_experiment(
            exp_id=args.id,
            brand_id=args.brand,
            hypothesis=args.hypothesis,
            variable=args.variable,
            control_val=args.control,
            variant_val=args.variant,
            platform=args.platform,
            fmt=args.format,
            min_sample_size=args.min_sample,
            status="active",
        )
        _emit({"status": "created", "id": args.id}, args.json)
        return 0
    if args.action == "list":
        _emit({"experiments": db.list_experiments(args.brand, status=args.status)}, args.json)
        return 0
    if args.action == "conclude":
        exps = [e for e in db.list_experiments(args.brand) if e["id"] == args.id]
        if not exps:
            _emit({"error": f"experiment '{args.id}' not found"}, args.json)
            return 1
        e = exps[0]
        db.upsert_experiment(
            exp_id=e["id"], brand_id=e["brand_id"], hypothesis=e["hypothesis"],
            variable=e["variable"], control_val=e["control_val"], variant_val=e["variant_val"],
            platform=e["platform"], fmt=e["format"], min_sample_size=e["min_sample_size"],
            status="concluded", conclusion=args.conclusion,
        )
        _emit({"status": "concluded", "id": args.id}, args.json)
        return 0
    return 1


def cmd_learn(args) -> int:
    if args.action == "import":
        from sme.analytics.growth import research
        _emit(research(Path(args.file), args.brand), args.json)
        return 0
    if args.action == "add":
        tips = [t.strip() for t in args.takeaways.split("|") if t.strip()]
        nid = db.add_learning_note(
            brand_id=args.brand, week=args.week, topic=args.topic,
            source_url=args.url, takeaways=tips, applied_to=args.applied_to or "",
        )
        _emit({"status": "added", "id": nid}, args.json)
        return 0
    if args.action == "list":
        _emit({"notes": db.list_learning_notes(args.brand, limit=args.limit)}, args.json)
        return 0
    return 1


def cmd_demo(args) -> int:
    out_mp4 = Path(args.out)
    capture_demo(args.url, out_mp4, duration_s=args.duration)
    _emit({"status": "captured", "url": args.url, "out": str(out_mp4)}, args.json)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="engine.py", description="PaperBond Social Media Engine")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp):
        sp.add_argument("--json", action="store_true", help="Compact single-line JSON output")

    for name, help_text in (("doctor", "Offline dependencies and role check"),
                            ("queue", "Inspect Postiz holds without network calls"),
                            ("backup", "Create verified SQLite backup including WAL")):
        sp = sub.add_parser(name, help=help_text)
        if name == "backup":
            sp.add_argument("destination")
        add_common(sp)
        sp.set_defaults(func=cmd_ops)

    sp = sub.add_parser("handoff", help="Stage verified media for independent publisher review")
    sp.add_argument("campaign")
    sp.add_argument("destination")
    add_common(sp)
    sp.set_defaults(func=cmd_ops)

    sp = sub.add_parser("product-check", help="Compare reviewed product code to a local checkout")
    sp.add_argument("repo")
    add_common(sp)
    sp.set_defaults(func=cmd_ops)

    sp = sub.add_parser("probe", help="Test configured voice + ASR or check Postiz mappings read-only")
    probes = sp.add_subparsers(dest="probe", required=True)
    voice = probes.add_parser("voice")
    voice.add_argument("--text", default="請先讀完這個故事，再回答問題。")
    voice.add_argument("--allow-paid", action="store_true")
    add_common(voice)
    add_common(probes.add_parser("accounts"))
    sp.set_defaults(func=cmd_probe)

    sp = sub.add_parser("validate", help="Validate campaign schema, claims whitelist, English, and font glyphs")
    sp.add_argument("campaign")
    sp.add_argument("--brand")
    add_common(sp)
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("render", help="Render campaign episodes with caching, LUFS mastering, cover, and QA")
    sp.add_argument("campaign")
    sp.add_argument("--brand")
    sp.add_argument("--only", help="Comma-separated episode IDs")
    sp.add_argument("--force", action="store_true")
    sp.add_argument("--no-subtitles", action="store_true")
    add_common(sp)
    sp.set_defaults(func=cmd_render)

    sp = sub.add_parser("qa", help="Summarize QA reports for a rendered campaign")
    sp.add_argument("--brand")
    sp.add_argument("campaign")
    add_common(sp)
    sp.set_defaults(func=cmd_qa)

    sp = sub.add_parser("plan", help="Build schedule plan with platform captions & UTM links")
    sp.add_argument("campaign")
    sp.add_argument("--brand")
    sp.add_argument("--start-date")
    sp.add_argument("--time")
    sp.add_argument("--platforms")
    sp.add_argument("--save")
    add_common(sp)
    sp.set_defaults(func=cmd_plan)

    sp = sub.add_parser("pick", help="Promote a hook and its narration into a new campaign file")
    sp.add_argument("campaign")
    sp.add_argument("episode")
    sp.add_argument("hook")
    sp.add_argument("output")
    add_common(sp)
    sp.set_defaults(func=cmd_pick)

    sp = sub.add_parser("studio", help="Offline hook previews and editorial review")
    sp.add_argument("campaign")
    sp.add_argument("--start-date")
    add_common(sp)
    sp.set_defaults(func=cmd_studio)

    sp = sub.add_parser("publish", help="Export bundles or publish via approved official adapter (postiz)")
    sp.add_argument("campaign")
    sp.add_argument("--brand")
    sp.add_argument("--adapter", default="export")
    sp.add_argument("--mode", choices=["draft", "schedule", "now"], default="draft")
    sp.add_argument("--start-date")
    sp.add_argument("--platforms")
    sp.add_argument("--force", action="store_true")
    add_common(sp)
    sp.add_argument("--time")
    sp.add_argument("--dry-run", action="store_true", help="Check without upload or reservation")
    sp.set_defaults(func=cmd_publish)

    sp = sub.add_parser("reconcile", help="Retry due failed publications")
    sp.add_argument("campaign")
    sp.add_argument("--brand")
    sp.add_argument("--adapter", default="postiz")
    sp.add_argument("--mode", choices=["draft", "schedule", "now"])
    add_common(sp)
    sp.set_defaults(func=cmd_reconcile)

    sp = sub.add_parser("brief", help="Generate token-efficient weekly Grokbot strategic brief")
    sp.add_argument("--brand", default="paperbond")
    sp.add_argument("--days", type=int, default=14)
    sp.add_argument("--compact", action="store_true", help="Return only creative decisions and signals")
    add_common(sp)
    sp.set_defaults(func=cmd_brief)

    sp = sub.add_parser("metrics", help="Import CSV/JSON metrics or sync from Postiz")
    msub = sp.add_subparsers(dest="action", required=True)
    for name in ("conversions", "export"):
        action = msub.add_parser(name)
        action.add_argument("file")
        add_common(action)
    m_imp = msub.add_parser("import")
    m_imp.add_argument("file")
    add_common(m_imp)
    m_syn = msub.add_parser("sync")
    add_common(m_syn)
    sp.set_defaults(func=cmd_metrics)

    sp = sub.add_parser("experiment", help="Manage growth experiments")
    esub = sp.add_subparsers(dest="action", required=True)
    assign = esub.add_parser("assign")
    assign.add_argument("--brand", default="paperbond")
    assign.add_argument("id")
    assign.add_argument("episodes", nargs="+")
    add_common(assign)
    ec = esub.add_parser("create")
    ec.add_argument("--id", required=True)
    ec.add_argument("--brand", default="paperbond")
    ec.add_argument("--hypothesis", required=True)
    ec.add_argument("--variable", required=True)
    ec.add_argument("--control", required=True)
    ec.add_argument("--variant", required=True)
    ec.add_argument("--platform", default="all")
    ec.add_argument("--format", default="short_video")
    ec.add_argument("--min-sample", type=int, default=5)
    add_common(ec)
    el = esub.add_parser("list")
    el.add_argument("--brand", default="paperbond")
    el.add_argument("--status")
    add_common(el)
    eend = esub.add_parser("conclude")
    eend.add_argument("--id", required=True)
    eend.add_argument("--brand", default="paperbond")
    eend.add_argument("--conclusion", required=True)
    add_common(eend)
    sp.set_defaults(func=cmd_experiment)

    sp = sub.add_parser("learn", help="Track weekly creative learning notes")
    lsub = sp.add_subparsers(dest="action", required=True)
    notes = lsub.add_parser("import")
    notes.add_argument("file")
    notes.add_argument("--brand", default="paperbond")
    add_common(notes)
    la = lsub.add_parser("add")
    la.add_argument("--brand", default="paperbond")
    la.add_argument("--week", required=True)
    la.add_argument("--topic", required=True)
    la.add_argument("--url", required=True)
    la.add_argument("--takeaways", required=True, help="Pipe-separated bullet takeaways")
    la.add_argument("--applied-to", default="")
    add_common(la)
    ll = lsub.add_parser("list")
    ll.add_argument("--brand", default="paperbond")
    ll.add_argument("--limit", type=int, default=10)
    add_common(ll)
    sp.set_defaults(func=cmd_learn)

    sp = sub.add_parser("demo", help="Capture authorized PaperBond web demo clip via Playwright")
    dsub = sp.add_subparsers(dest="action", required=True)
    dc = dsub.add_parser("capture")
    dc.add_argument("url")
    dc.add_argument("--out", default="out/demo/paperbond_demo.mp4")
    dc.add_argument("--duration", type=float, default=6.0)
    add_common(dc)
    sp.set_defaults(func=cmd_demo)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        role = os.getenv("SME_ROLE", "creative")
        if role not in {"creative", "publisher"}:
            raise PolicyViolation("unknown worker role")
        if role == "publisher" and (args.cmd in {"render", "demo", "pick", "studio", "handoff"} or
                                    (args.cmd == "probe" and args.probe == "voice")):
            raise PolicyViolation("publisher cannot execute creative jobs")
        if role != "publisher" and args.cmd in {"render", "demo", "probe"} and (
                os.getenv("POSTIZ_API_KEY") or os.getenv("POSTIZ_API_KEY_FILE")):
            raise PolicyViolation("remove publisher credentials from creative worker")
        return int(args.func(args))
    except PolicyViolation as exc:
        _emit({"error": "POLICY_VIOLATION", "message": str(exc)}, getattr(args, "json", False))
        return 2
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, subprocess.SubprocessError,
            RuntimeError, AttributeError) as exc:
        if not getattr(args, "json", False):
            raise
        # Secrets can appear in subprocess arguments, paths and remote exception bodies.
        _emit({"error": type(exc).__name__, "command": args.cmd,
               "message": str(exc)[:240] if isinstance(exc, ValueError) else "Check inputs and engine doctor"}, True)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
