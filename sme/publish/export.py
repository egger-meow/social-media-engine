"""Offline export adapter: bundles video/slides, cover, captions, UTM links, and human SCHEDULE.md."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .. import db
from ..policy import check_adapter, check_publish_ready
from .base import PublishAdapter


class ExportAdapter(PublishAdapter):
    name = "export"

    def publish_item(
        self,
        *,
        campaign_id: str,
        ep: dict,
        media_dir: Path,
        qa_report: dict,
        platform: str,
        caption: dict,
        scheduled_utc: str,
        mode: str = "draft",
        force: bool = False,
    ) -> dict:
        check_adapter(self.name, [platform])
        # Export still refuses FAILED QA; it only relaxes narration_verified for offline preview bundles.
        check_publish_ready(qa_report, require_narration_verified=False)

        eid = ep["id"]
        exp_dir = media_dir / "export"
        cap_dir = exp_dir / "captions"
        cap_dir.mkdir(parents=True, exist_ok=True)

        # Regenerate changed bundles without retaining obsolete slides or captions.
        manifest_path = exp_dir / "manifest.json"
        revision = qa_report.get("evidence", {})
        if manifest_path.exists() and json.loads(manifest_path.read_text("utf-8")).get("revision") != revision:
            for old in [*exp_dir.glob("slide_*.png"), *cap_dir.glob("*.txt"),
                        exp_dir / "video.mp4", exp_dir / "cover.png", exp_dir / "cover_4x5.png", manifest_path]:
                old.unlink(missing_ok=True)

        copied: list[str] = []
        if ep.get("format") == "carousel":
            for sl in sorted(media_dir.glob("slide_*.png")):
                dst = exp_dir / sl.name
                if not dst.exists() or force:
                    shutil.copy2(sl, dst)
                copied.append(dst.name)
        else:
            for name in ("video.mp4", "cover.png", "cover_4x5.png"):
                src = media_dir / name
                if src.exists():
                    dst = exp_dir / name
                    if not dst.exists() or force:
                        shutil.copy2(src, dst)
                    copied.append(name)

        cap_file = cap_dir / f"{platform}.txt"
        body = (f"TITLE: {caption['title']}\n\n" if caption.get("title") else "") + caption["text"] + f"\n\nUTM: {caption['utm_url']}\n"
        cap_file.write_text(body, "utf-8")

        manifest_path = exp_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {"episode_id": eid, "campaign_id": campaign_id, "platforms": {}}
        manifest["revision"] = revision
        preview = ("reviewer" in ep.get("claim_ids", []) or not qa_report.get("narration_verified")
                   or (ep.get("template") == "hyperframes" and qa_report.get("layout_checked") is not True))
        manifest["preview_only"] = preview
        manifest["assets"] = copied
        manifest["narration_verified"] = bool(qa_report.get("narration_verified"))
        manifest["platforms"][platform] = {
            "scheduled_utc": scheduled_utc,
            "mode": mode,
            "caption_file": f"captions/{platform}.txt",
            "utm_url": caption["utm_url"],
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")

        # Write human-friendly SCHEDULE.md
        lines = [
            f"# {eid} — " + ("僅供內部預覽，請勿發布" if preview else "人工排程發片包"),
            "",
            f"- 活動：`{campaign_id}`",
            f"- 旁白 ASR 反查：{'已通過' if qa_report.get('narration_verified') else '未完成（僅預覽，正式發片前請切換真實 TTS 並通過反查）'}",
            f"- 素材：{', '.join(f'`{a}`' for a in copied)}",
            "",
            "## 各平台文案與建議時間",
            "",
        ]
        for pl, info in manifest["platforms"].items():
            lines += [
                f"### {pl}",
                f"- 建議 UTC 時間：`{info['scheduled_utc']}`",
                f"- 文案檔：`{info['caption_file']}`",
                f"- UTM：`{info['utm_url']}`",
                "",
            ]
        (exp_dir / "SCHEDULE.md").write_text("\n".join(lines), "utf-8")

        phash = db.content_hash({"eid": eid, "platform": platform, "caption": caption, "at": scheduled_utc})
        db.upsert_publication(
            episode_id=eid, platform=platform, adapter=self.name, mode="export",
            status="exported", scheduled_at=scheduled_utc, payload_hash=phash,
        )
        return {"episode_id": eid, "platform": platform, "adapter": self.name, "status": "exported", "export_dir": str(exp_dir)}
