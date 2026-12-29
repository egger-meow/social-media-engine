"""Publisher adapter base interface, Taiwan parent-peak scheduling, and retry reconciliation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..captions import generate_captions
from ..policy import SUPPORTED_PLATFORMS

DEFAULT_PLATFORMS = ["instagram", "facebook", "threads", "youtube", "tiktok", "x"]


def build_schedule_plan(
    campaign: dict,
    brand: dict,
    *,
    start_date: str | None = None,
    platforms: list[str] | None = None,
    tz_name: str = "Asia/Taipei",
    time_local: str = "20:30",
) -> list[dict]:
    """Generate a calm daily schedule in Taiwan parent peak evening window (UTC ISO output)."""
    plats = platforms or campaign.get("platforms") or DEFAULT_PLATFORMS
    plats = [p for p in plats if p in SUPPORTED_PLATFORMS]
    tz = ZoneInfo(tz_name)
    hh, mm = (int(x) for x in time_local.split(":", 1))
    if start_date:
        base_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    else:
        base_d = (datetime.now(tz) + timedelta(days=1)).date()

    cid = campaign["campaign_id"]
    plan: list[dict] = []
    for idx, ep in enumerate(campaign.get("episodes") or []):
        dt_local = datetime(base_d.year, base_d.month, base_d.day, hh, mm, tzinfo=tz) + timedelta(days=idx)
        dt_utc = dt_local.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        targets = list(dict.fromkeys(plats))
        if ep.get("format") == "carousel":
            targets = [p for p in targets if p != "youtube" and
                       (p != "x" or len(ep.get("slides", [])) <= 4)]
        caps = generate_captions(ep, cid, brand, targets)
        plan.append({
            "episode_id": ep["id"],
            "format": ep.get("format", "short_video"),
            "template": ep.get("template", ""),
            "scheduled_local": dt_local.isoformat(),
            "scheduled_utc": dt_utc,
            "platforms": targets,
            "captions": caps,
        })
    return plan


class PublishAdapter(ABC):
    name: str

    @abstractmethod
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
        raise NotImplementedError


def reconcile_failed(adapter: PublishAdapter, campaign: dict, brand: dict, out_root: Path, mode: str = "draft") -> list[dict]:
    """Retry due failed publications recorded in SQLite."""
    import json

    ep_map = {e["id"]: e for e in (campaign.get("episodes") or [])}
    cid = campaign["campaign_id"]
    due = db.list_retryable_publications(adapter=adapter.name)
    results: list[dict] = []
    for row in due:
        eid = row["episode_id"]
        if eid not in ep_map or (mode and mode != row["mode"]):
            continue
        ep = ep_map[eid]
        plat = row["platform"]
        media_dir = out_root / cid / eid
        qa_path = media_dir / "qa_report.json"
        qa_report = json.loads(qa_path.read_text("utf-8")) if qa_path.exists() else {}
        cap = generate_captions(ep, cid, brand, [plat])[plat]
        res = adapter.publish_item(
            campaign_id=cid,
            ep=ep,
            media_dir=media_dir,
            qa_report=qa_report,
            platform=plat,
            caption=cap,
            scheduled_utc=row["scheduled_at"],
            mode=row["mode"],
            force=False,
        )
        results.append(res)
    return results
