"""Official Postiz Public API v1 publisher adapter.

Strict rules:
- Authorization header is the raw API key (per docs.postiz.com/public-api/posts/create).
- Fails closed unless publishing.enabled=true, POSTIZ_API_KEY is set, integration ID is mapped,
  QA passed, and narration ASR verification passed (when require_narration_verified=true).
- Idempotent via SQLite publications table; failures record backoff timestamps for reconcile.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import requests

from .. import db
from ..evidence import verify
from ..policy import PolicyViolation, check_adapter, check_publish_ready
from .base import PublishAdapter


class PostizAdapter(PublishAdapter):
    name = "postiz"

    def __init__(self, cfg: dict, session: requests.Session | None = None):
        self.cfg = cfg
        self.pcfg = (cfg.get("publishing") or {}).get("postiz") or {}
        self.base_url = str(self.pcfg.get("base_url") or os.environ.get("POSTIZ_BASE_URL", "https://api.postiz.com/public/v1")).rstrip("/")
        if self.base_url != "https://api.postiz.com/public/v1":
            raise PolicyViolation("only the approved Postiz cloud endpoint is enabled")
        self.api_key_env = str(self.pcfg.get("api_key_env") or "POSTIZ_API_KEY")
        self.integrations = dict(self.pcfg.get("integrations") or {})
        self.session = session or requests.Session()

    def _headers(self) -> dict[str, str]:
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise PolicyViolation(f"missing env var {self.api_key_env}: refusing to call Postiz API")
        # Postiz Public API uses raw API key directly in Authorization header (no 'Bearer ' prefix)
        return {"Authorization": key}

    def list_integrations(self) -> list[dict]:
        resp = self.session.get(f"{self.base_url}/integrations", headers=self._headers(), timeout=30, allow_redirects=False)
        resp.raise_for_status()
        return resp.json()

    def upload_file(self, path: Path, adjust: bool = False) -> dict:
        mime = "video/mp4" if path.suffix.lower() == ".mp4" else ("image/png" if path.suffix.lower() == ".png" else "image/jpeg")
        with path.open("rb") as fh:
            resp = self.session.post(
                f"{self.base_url}/upload",
                headers=self._headers(),
                files={"file": (path.name, fh, mime)},
                data={"adjust": "true" if adjust else "false"},
                timeout=180, allow_redirects=False,
            )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "processing" and data.get("id"):
            for _ in range(15):
                time.sleep(2)
                st = self.session.get(f"{self.base_url}/media/{data['id']}/status", headers=self._headers(), timeout=30, allow_redirects=False)
                st.raise_for_status()
                cur = st.json()
                if cur.get("status") == "ready":
                    return {**data, **cur}
            raise TimeoutError("media still processing")
        if data.get("status") not in (None, "ready"):
            raise PolicyViolation("upload not ready")
        return data

    def _platform_settings(self, platform: str, caption: dict) -> dict:
        if platform == "instagram":
            return {"__type": "instagram", "post_type": "post"}
        if platform == "facebook":
            return {"__type": "facebook"}
        if platform == "threads":
            return {"__type": "threads"}
        if platform == "youtube":
            return {"__type": "youtube", "title": caption.get("title") or caption["text"][:95], "type": "public"}
        if platform == "tiktok":
            defaults = {
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "duet": False,
                "stitch": False,
                "comment": True,
                "autoAddMusic": False,
                "brand_content_toggle": False,
                "brand_organic_toggle": True,
                "content_posting_method": "DIRECT_POST",
            }
            defaults.update(self.pcfg.get("tiktok_defaults") or {})
            return {"__type": "tiktok", **defaults}
        if platform == "x":
            return {"__type": "x", "who_can_reply_post": "everyone"}
        raise PolicyViolation(f"unsupported Postiz platform: {platform}")

    def build_payload(
        self,
        *,
        platform: str,
        integration_id: str,
        caption: dict,
        uploaded_media: list[dict],
        scheduled_utc: str,
        mode: str,
    ) -> dict:
        post_type = mode if mode in ("draft", "schedule", "now") else "draft"
        return {
            "type": post_type,
            "date": scheduled_utc,
            "shortLink": False,
            "tags": [],
            "posts": [
                {
                    "integration": {"id": integration_id},
                    "value": [{"content": caption["text"], "image": uploaded_media}],
                    "settings": self._platform_settings(platform, caption),
                }
            ],
        }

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
        pub_cfg = self.cfg.get("publishing") or {}
        if pub_cfg.get("enabled") is not True:
            raise PolicyViolation("publishing.enabled is false: refusing network publish to Postiz")
        check_publish_ready(qa_report)
        verify(campaign_id, ep, media_dir, qa_report)
        if mode not in ("draft", "schedule", "now"):
            raise PolicyViolation("invalid post mode")
        if ep.get("format") == "carousel" and (platform == "youtube" or
                (platform == "x" and len(qa_report["evidence"]["assets"]) > 4)):
            raise PolicyViolation("unsupported slide set")

        eid = ep["id"]
        existing = db.get_publication(eid, platform, self.name)
        if existing and existing["status"] in ("scheduled", "draft", "published"):
            if mode != existing["mode"]:
                raise PolicyViolation("existing remote item in a different mode, review it in Postiz")
            return {"episode_id": eid, "platform": platform, "adapter": self.name, "status": "skipped_duplicate", "remote_post_id": existing["remote_post_id"]}

        integration_id = str(self.integrations.get(platform) or "").strip()
        if not integration_id:
            raise PolicyViolation(f"no Postiz integration ID configured for platform '{platform}'")

        # Fail closed on missing auth before uploading anything
        headers = self._headers()
        retries = int(existing["retries"]) + 1 if existing and existing["status"] == "failed" else 0
        payload_hash = db.content_hash({
            "evidence": qa_report["evidence"], "account": integration_id, "platform": platform,
            "caption": caption, "at": scheduled_utc, "mode": mode,
            "settings": self._platform_settings(platform, caption),
        })
        if not db.reserve_post(eid, platform, self.name, mode, scheduled_utc, payload_hash):
            raise PolicyViolation(f"{eid}/{platform}: check publication state before resubmitting")
        submitted = False
        try:
            media_items: list[dict] = []
            if ep.get("format") == "carousel":
                for sl in sorted(media_dir.glob("slide_*.png")):
                    up = self.upload_file(sl, adjust=False)
                    media_items.append({"id": up["id"], "path": up["path"]})
            else:
                mp4 = media_dir / "video.mp4"
                up = self.upload_file(mp4, adjust=False)
                # Use 3000ms (or earlier) thumbnail timestamp when supported
                item = {"id": up["id"], "path": up["path"], "thumbnailTimestamp": 1500}
                media_items.append(item)

            payload = self.build_payload(
                platform=platform,
                integration_id=integration_id,
                caption=caption,
                uploaded_media=media_items,
                scheduled_utc=scheduled_utc,
                mode=mode,
            )
            submitted = True
            resp = self.session.post(
                f"{self.base_url}/posts",
                headers={**headers, "Content-Type": "application/json"},
                json=payload,
                timeout=60, allow_redirects=False,
            )
            resp.raise_for_status()
            res = resp.json()
            first = res[0] if isinstance(res, list) and res else res
            remote_id = str((first or {}).get("postId") or "")
            if not remote_id.strip():
                raise ValueError("missing Postiz postId")
            status = "draft" if mode == "draft" else ("published" if mode == "now" else "scheduled")
            db.upsert_publication(
                episode_id=eid, platform=platform, adapter=self.name, mode=mode,
                status=status, scheduled_at=scheduled_utc, remote_post_id=remote_id,
                payload_hash=payload_hash, retries=retries,
            )
            return {"episode_id": eid, "platform": platform, "adapter": self.name, "status": status, "remote_post_id": remote_id}
        except Exception as exc:
            status = "unknown" if submitted else "failed"
            db.upsert_publication(
                episode_id=eid, platform=platform, adapter=self.name, mode=mode,
                status=status, scheduled_at=scheduled_utc, payload_hash=payload_hash,
                retries=retries, last_error=str(exc),
            )
            return {"episode_id": eid, "platform": platform, "adapter": self.name, "status": status, "error": str(exc)}
