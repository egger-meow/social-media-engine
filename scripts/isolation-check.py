"""Exercise actual Compose boundaries with disposable state and a synthetic key."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--handoff", type=Path, help="Also dry-run this local staging bundle using synthetic IDs")
    args = parser.parse_args()
    project = "sme-check-" + uuid4().hex[:10]
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        approved = root / "approved"
        approved.mkdir()
        secret = root / "key"
        secret.write_text("offline-test-only", encoding="utf-8")
        env = {**os.environ, "SME_APPROVED_DIR": str(approved), "SME_POSTIZ_FILE": str(secret)}

        def compose(*args):
            subprocess.run(["docker", "compose", "-p", project, "--profile", "publisher", *args],
                           env=env, check=True, cwd=Path(__file__).resolve().parents[1])

        try:
            compose("build", "creative", "publisher")
            for role in ("creative", "publisher"):
                compose("run", "--rm", "--no-deps", "--entrypoint", "python", role, "-c", """
import os
from pathlib import Path
from sme.operations import doctor
role = os.environ['SME_ROLE']
creative = role == 'creative'
assert os.getuid() == (12001 if creative else 12002)
assert not os.access('/engine', os.W_OK)
assert Path('/engine/templates/hyperframes/paperbond-kinetic/index.html').is_file()
assert not os.access('/publisher' if creative else '/creative', os.R_OK)
assert not os.access('/approved', os.W_OK)
assert not Path('/var/run/docker.sock').exists()
if creative:
    assert not Path('/approved').exists()
    assert not Path('/run/secrets/postiz').exists()
    assert os.listdir('/sys/class/net') == ['lo']
else:
    assert Path('/run/secrets/postiz').read_text() == 'offline-test-only'
    assert Path('/approved').is_dir()
status = doctor()
assert not status['local_issues'] and 'disabled' in status['publisher_issues'], status
print(role, 'isolation OK')
""")
            if args.handoff:
                shutil.copytree(args.handoff / "out", approved / "out", symlinks=True)
                campaign = json.loads((args.handoff / "campaign.json").read_text("utf-8"))
                (approved / "campaign.json").write_text(json.dumps(campaign), "utf-8")
                ids = {p: "test-" + p for p in campaign["platforms"]}
                (approved / "config.json").write_text(json.dumps({"publishing": {
                    "enabled": True, "postiz": {"integrations": ids}}}), "utf-8")
                compose("run", "--rm", "--no-deps", "--entrypoint", "python", "publisher", "-c", """
from unittest.mock import patch
import engine
with patch("requests.Session.request", side_effect=AssertionError("network forbidden")) as network:
    assert engine.main(["publish", "/approved/campaign.json", "--adapter", "postiz",
                        "--mode", "draft", "--dry-run", "--json"]) == 0
    network.assert_not_called()
""")
        finally:
            # Only this invocation's random Compose project owns these ephemeral volumes.
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()
