"""Detect stale review artifacts. Local integrity checks, not a signature."""
import hashlib
import json

from . import db
from .policy import PolicyViolation


def media_files(ep, directory):
    if ep.get("format") == "carousel":
        return sorted(directory.glob("slide_*.png"))
    return [directory / "video.mp4"]


def fingerprint(cid, ep, directory):
    files = media_files(ep, directory)
    if not files or any(not p.is_file() or not p.stat().st_size for p in files):
        raise PolicyViolation("missing or empty render")
    hashes = {}
    for path in files:
        with path.open("rb") as stream:
            hashes[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"campaign": cid, "episode": db.content_hash(ep), "assets": hashes}


def seal(cid, ep, directory, qa, digest):
    qa.update(evidence=fingerprint(cid, ep, directory), render_key=digest)
    tmp = directory / ".qa.tmp"
    tmp.write_text(json.dumps(qa, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(directory / "qa_report.json")


def verify(cid, ep, directory, qa):
    if qa.get("evidence") != fingerprint(cid, ep, directory):
        raise PolicyViolation(f"{ep['id']}: stale or missing QA evidence, render again")
