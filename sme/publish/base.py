"""Publisher adapter base interface, Taiwan parent-peak scheduling, and retry reconciliation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..captions import generate_captions
from ..policy import PolicyViolation, check_adapter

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
    plats = platforms if platforms is not None else campaign.get("platforms", DEFAULT_PLATFORMS)
    if not isinstance(plats, list) or not plats:
        raise PolicyViolation("no publication platforms selected")
    check_adapter("export", plats)
    tz = ZoneInfo(tz_name)
    occupied = set()
    if start_date:
        base_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    else:
        base_d = (datetime.now(tz) + timedelta(days=1)).date()

    cid = campaign["campaign_id"]
    plan: list[dict] = []
    for idx, ep in enumerate(campaign.get("episodes") or []):
        offset = ep.get("day_offset", idx)
        if type(offset) is not int or not 0 <= offset <= 365:
            raise ValueError("invalid day_offset")
        time = datetime.strptime(ep.get("time_local", time_local), "%H:%M").time()
        dt_local = datetime.combine(base_d + timedelta(days=offset), time, tzinfo=tz)
        dt_utc = dt_local.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        targets = list(dict.fromkeys(plats))
        if ep.get("format") == "carousel":
            targets = [p for p in targets if p != "youtube" and
                       (p != "x" or len(ep.get("slides", [])) <= 4)]
        for p in targets:
            if (p, dt_utc) in occupied:
                raise PolicyViolation(f"schedule collision: {p} {dt_utc}")
            occupied.add((p, dt_utc))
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
        try:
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
        except (ValueError, PolicyViolation, OSError) as exc:
            res = {"episode_id": eid, "platform": plat, "status": "blocked", "reason": type(exc).__name__}
        results.append(res)
    return results
