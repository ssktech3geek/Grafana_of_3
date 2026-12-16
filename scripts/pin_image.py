"""Pins the Grafana LGTM image to the exact digest that is running now (reproducible demo).

  python scripts/pin_image.py        # run after `docker compose up` works; writes LGTM_IMAGE into .env
"""
import re
import subprocess
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    try:
        cid = sh("docker", "compose", "ps", "-q", "lgtm")
        image_id = sh("docker", "inspect", "--format", "{{.Image}}", cid)
        digests = sh("docker", "image", "inspect", image_id, "--format", "{{json .RepoDigests}}")
        ref = re.search(r'"([^"]+@sha256:[0-9a-f]+)"', digests)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print("could not inspect the running container (is `docker compose up` running?):", exc)
        return 1
    if not ref:
        print("no repo digest found; the image was built locally. Pin by tag instead: LGTM_IMAGE=grafana/otel-lgtm:<tag>")
        return 1
    text = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    line = f"LGTM_IMAGE={ref.group(1)}"
    text = re.sub(r"^LGTM_IMAGE=.*$", line, text, flags=re.M) if re.search(r"^LGTM_IMAGE=", text, re.M) else text.rstrip("\n") + f"\n{line}\n"
    ENV.write_text(text, encoding="utf-8")
    print("pinned:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
