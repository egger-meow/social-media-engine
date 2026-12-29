"""Hard-coded publishing policy. This is architecture, not a suggestion.

Grokbot must never publish to Meta surfaces (Instagram, Facebook, Threads) through a
browser, session cookies, stealth tooling or any unofficial channel. Only adapters in
OFFICIAL_ADAPTERS may publish, and only after QA passes. Everything else fails closed and
falls back to an export bundle for human scheduling.
"""
from __future__ import annotations

import re

META_PLATFORMS = frozenset({"instagram", "facebook", "threads"})
SUPPORTED_PLATFORMS = frozenset({"instagram", "facebook", "threads", "youtube", "tiktok", "x"})

# adapter name -> description. Each publishes only via an official API or an approved
# scheduler that itself uses official platform APIs.
OFFICIAL_ADAPTERS = {
    "export": "No network. Writes an upload bundle for a human to schedule.",
    "postiz": "Postiz public API (scheduler using official platform integrations).",
}

# Anything that smells like UI automation is rejected outright, regardless of platform.
_FORBIDDEN_ADAPTER = re.compile(
    r"(browser|playwright|puppeteer|selenium|cookie|session|stealth|undetected|webdriver|ui[-_]?auto|instagrapi|unofficial)",
    re.I,
)


class PolicyViolation(RuntimeError):
    pass


def check_adapter(adapter: str, platforms: list[str]) -> None:
    if _FORBIDDEN_ADAPTER.search(adapter or ""):
        raise PolicyViolation(f"adapter '{adapter}' looks like browser/session automation: forbidden")
    if adapter not in OFFICIAL_ADAPTERS:
        raise PolicyViolation(f"adapter '{adapter}' is not an approved official adapter {sorted(OFFICIAL_ADAPTERS)}")
    unknown = set(platforms) - SUPPORTED_PLATFORMS
    if unknown:
        raise PolicyViolation(f"unsupported platforms: {sorted(unknown)}")


def check_publish_ready(qa_report: dict, require_narration_verified: bool = True) -> None:
    """Fail closed unless QA passed. Called by every network adapter before any request."""
    if not isinstance(qa_report, dict) or not qa_report:
        raise PolicyViolation("no QA report: refusing to publish")
    if qa_report.get("passed") is not True or any(c.get("status") == "fail" for c in qa_report.get("checks", [])):
        failed = [c["name"] for c in qa_report.get("checks", []) if c.get("status") == "fail"]
        raise PolicyViolation(f"QA failed ({', '.join(failed) or 'unknown'}): refusing to publish")
    if require_narration_verified and qa_report.get("narration_verified") is not True:
        raise PolicyViolation("narration not back-transcribed/verified (silent or unchecked TTS): refusing to publish")


def check_release(ep: dict, qa_report: dict) -> None:
    if "reviewer" in ep.get("claim_ids", []):
        raise PolicyViolation("Reviewer availability unconfirmed, internal preview only")
    if ep.get("template") == "hyperframes" and qa_report.get("layout_checked") is not True:
        raise PolicyViolation("HyperFrames layout check required")
    check_publish_ready(qa_report)


def assert_no_meta_browser(action: str) -> None:
    """Call-site guard for any helper that could touch a browser (e.g. product demo capture)."""
    lowered = action.lower()
    for host in ("instagram.com", "facebook.com", "threads.net", "threads.com", "business.facebook.com", "meta.com"):
        if host in lowered:
            raise PolicyViolation(f"browser access to {host} is forbidden for agents")
