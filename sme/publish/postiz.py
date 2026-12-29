"""Official Postiz Public API v1 publisher adapter.

Strict rules:
- Authorization header is the raw API key (per docs.postiz.com/public-api/posts/create).
- Fails closed unless publishing.enabled=true, POSTIZ_API_KEY is set, integration ID is mapped,
  QA passed, and narration ASR verification passed.
- Idempotent via SQLite publications table; failures record backoff timestamps for reconcile.
"""
from __future__ import annotations

import os
import hashlib
from datetime import datetime, timezone
import time
from pathlib import Path

import requests

from .. import db
from ..evidence import verify
from ..policy import PolicyViolation, check_adapter, check_release
from .base import PublishAdapter


def api_key(name):
    secret_file = os.getenv("POSTIZ_API_KEY_FILE")
    if secret_file:
        return Path(secret_file).read_text("utf-8").strip()
    return os.getenv(name, "").strip()


def check_schedule(mode, scheduled):
    if mode == "schedule":
        stamp = datetime.fromisoformat(scheduled)
        if stamp.utcoffset() is None or stamp <= datetime.now(timezone.utc):
            raise PolicyViolation("schedule requires a future timestamp with timezone")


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
        self._checked = set()
        self.session = session if session is not None else requests.Session()

    def _headers(self) -> dict[str, str]:
        if os.getenv("SME_ROLE", "creative") != "publisher":
            raise PolicyViolation("creative worker cannot access Postiz")
        key = api_key(self.api_key_env)
        if not key:
            raise PolicyViolation(f"missing env var {self.api_key_env}: refusing to call Postiz API")
        # Postiz Public API uses raw API key directly in Authorization header (no 'Bearer ' prefix)
        return {"Authorization": key}

    def list_integrations(self) -> list[dict]:
        resp = self.session.get(f"{self.base_url}/integrations", headers=self._headers(), timeout=30, allow_redirects=False)
        if resp.status_code != 200:
            raise PolicyViolation("Postiz integration lookup failed")
        rows = resp.json()
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise PolicyViolation("unexpected Postiz integration response")
        return rows

    def check_accounts(self, platforms=None):
        targets = sorted(set(platforms if platforms is not None else
                             [k for k, v in self.integrations.items() if v]))
        check_adapter(self.name, targets)
        if not targets:
            raise PolicyViolation("no mapped Postiz accounts")
        self._checked.clear()
        rows = self.list_integrations()
        states = {}
        for platform in targets:
            expected = str(self.integrations.get(platform) or "").strip()
            matches = [r for r in rows if expected and r.get("id") == expected]
            if len(matches) != 1:
                states[platform] = "missing_or_ambiguous"
            elif matches[0].get("identifier") != platform:
                states[platform] = "provider_mismatch"
            elif matches[0].get("disabled") is not False or matches[0].get("refreshNeeded") is not False:
                states[platform] = "disabled_or_disconnected"
            else:
                states[platform] = "ready"
        passed = all(state == "ready" for state in states.values())
        if passed:
            self._checked = {(p, self.integrations[p].strip()) for p in targets}
        return {"passed": passed, "accounts": states, "read_only": True}

    def upload_file(self, path: Path, *, expected: str, adjust: bool = False) -> dict:
        mime = "video/mp4" if path.suffix.lower() == ".mp4" else ("image/png" if path.suffix.lower() == ".png" else "image/jpeg")
        # Send the same immutable bytes that passed the last integrity check.
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise PolicyViolation("asset changed during upload")

        resp = self.session.post(
            f"{self.base_url}/upload",
            headers=self._headers(),
            files={"file": (path.name, content, mime)},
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

    def preflight(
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
        check_release(ep, qa_report)
        pub_cfg = self.cfg.get("publishing") or {}
        if pub_cfg.get("enabled") is not True:
            raise PolicyViolation("publishing.enabled is false: refusing network publish to Postiz")
        verify(campaign_id, ep, media_dir, qa_report)
        if mode not in ("draft", "schedule", "now"):
            raise PolicyViolation("invalid post mode")
        if ep.get("format") == "carousel" and (platform == "youtube" or
                (platform == "x" and len(qa_report["evidence"]["assets"]) > 4)):
            raise PolicyViolation("unsupported slide set")

        eid = ep["id"]
        existing = db.get_publication(eid, platform, self.name)
        integration_id = str(self.integrations.get(platform) or "").strip()
        if not integration_id:
            raise PolicyViolation(f"no Postiz integration ID configured for platform '{platform}'")

        # Fail closed on missing auth before uploading anything
        self._headers()
        retries = int(existing["retries"]) + 1 if existing and existing["status"] == "failed" else 0
        payload_hash = db.content_hash({
            "evidence": qa_report["evidence"], "account": integration_id, "platform": platform,
            "caption": caption, "at": scheduled_utc, "mode": mode,
            "settings": self._platform_settings(platform, caption),
        })
        if existing:
            if existing["payload_hash"] != payload_hash:
                raise PolicyViolation(f"{eid}/{platform}: different revision, account, mode or date under existing ID")
            if existing["status"] in ("scheduled", "draft", "published", "submitted"):
                return {"status": "skipped_duplicate", "remote_post_id": existing["remote_post_id"]}
            if (existing["status"] != "failed" or existing["retries"] >= 5
                    or existing["next_retry_at"] > db.now_iso()):
                raise PolicyViolation(f"{eid}/{platform}: publication held ({existing['status']})")
        check_schedule(mode, scheduled_utc)
        return {"status": "ready", "integration": integration_id, "hash": payload_hash, "retries": retries}

    def publish_item(self, *, campaign_id, ep, media_dir, qa_report, platform, caption,
                     scheduled_utc, mode="draft", force=False):
        ready = self.preflight(campaign_id=campaign_id, ep=ep, media_dir=media_dir,
                               qa_report=qa_report, platform=platform, caption=caption,
                               scheduled_utc=scheduled_utc, mode=mode)
        eid = ep["id"]
        if ready["status"] == "skipped_duplicate":
            return dict(ready, episode_id=eid, platform=platform, adapter=self.name)
        integration_id = ready["integration"]
        if (platform, integration_id) not in self._checked:
            if not self.check_accounts([platform])["passed"]:
                raise PolicyViolation("Postiz account unavailable or mismatched")
        payload_hash, retries = ready["hash"], ready["retries"]
        headers = self._headers()
        if not db.reserve_post(eid, platform, self.name, mode, scheduled_utc, payload_hash):
            raise PolicyViolation(f"{eid}/{platform}: check publication state before resubmitting")
        submitted = False
        try:
            media_items: list[dict] = []
            for name, expected in sorted(qa_report["evidence"]["assets"].items()):
                up = self.upload_file(media_dir / name, expected=expected)
                if not up.get("id") or not up.get("path"):
                    raise ValueError("incomplete media response")
                item = {"id": up["id"], "path": up["path"]}
                if name == "video.mp4":
                    item["thumbnailTimestamp"] = 1500
                media_items.append(item)

            check_schedule(mode, scheduled_utc)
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
            if isinstance(res, list) and len(res) != 1:
                raise ValueError("unexpected Postiz result count")
            first = res[0] if isinstance(res, list) else res
            if first.get("integration", integration_id) != integration_id:
                raise ValueError("unexpected Postiz account")
            remote_id = str((first or {}).get("postId") or "")
            if not remote_id.strip():
                raise ValueError("missing Postiz postId")
            status = "draft" if mode == "draft" else ("submitted" if mode == "now" else "scheduled")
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
                retries=retries, last_error=type(exc).__name__,
            )
            return {"episode_id": eid, "platform": platform, "adapter": self.name, "status": status, "error": type(exc).__name__}
