"""Run an offline example batch with isolated state and no inherited secrets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import site
import tempfile

root = Path(__file__).resolve().parents[1]
campaign = Path(sys.argv[1] if len(sys.argv) > 1 else root / "examples/campaign.json").resolve()
data = json.loads(campaign.read_text("utf-8"))
if any(ep.get("template") == "hyperframes" for ep in data["episodes"]):
    raise SystemExit("Only built-in templates supported for offline rehearsal")
with tempfile.TemporaryDirectory() as scratch:
    stage = Path(scratch)
    cfg = stage / "config.json"
    cfg.write_text(json.dumps({"render": {"preset": "veryfast"}, "audio": {"music_dir": str(stage / "empty")}}))
    env = {"PATH": os.environ["PATH"], "HOME": str(stage), "SME_ROLE": "creative",
           "SME_CONFIG": str(cfg), "SME_OUT": str(stage / "out"), "SME_CACHE": str(stage / "cache"),
           "SME_DB": str(stage / "engine.sqlite3"), "PYTHONUTF8": "1", "PYTHONPATH": site.getusersitepackages()}

    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
        env["TEMP"] = env["TMP"] = str(stage)

    def run(*args):
        proc = subprocess.run([sys.executable, "engine.py", *args, "--json"], cwd=root,
                              env=env, capture_output=True, encoding="utf-8", timeout=3600)
        if proc.returncode:
            raise SystemExit(proc.stdout[-1500:] or proc.stderr[-1500:])
        return json.loads(proc.stdout)

    run("doctor")
    run("validate", campaign)
    rendered = run("render", campaign)["rendered"]
    again = run("render", campaign)["rendered"]
    if not all(ep["cached"] for ep in again):
        raise SystemExit("second pass missed render cache")
    run("qa", campaign)
    studio = run("studio", campaign)
    preview = run("publish", campaign, "--adapter", "export", "--dry-run")
    bundle = run("publish", campaign, "--adapter", "export")
    if studio["planned"] != preview["targets"] or len(bundle["results"]) != studio["planned"]:
        raise SystemExit("review, schedule and bundle counts disagree")
    run("backup", stage / "backup.sqlite3")
    print(json.dumps({"episodes": len(rendered), "cache_hits": len(again),
                      "offline_exports": len(bundle["results"]), "backup": "ok"}))
