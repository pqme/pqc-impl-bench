"""Recover hash-checked frozen source/fixtures from locally available base images."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import uuid

from .common import INVENTORY


def extract(item: dict, destination: Path):
    def valid(path, expected):
        return (
            path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected
        )

    files = item["extracted_source_files"]
    destination.mkdir(parents=True, exist_ok=True)
    if all(valid(destination / f["path"], f["sha256"]) for f in files):
        return
    for f in files:
        path = destination / f["path"]
        if path.exists() and not valid(path, f["sha256"]):
            raise ValueError(f"refusing to replace a different source: {path}")
    name = "pqc-case-sources-" + uuid.uuid4().hex[:16]

    def command(*args):
        return subprocess.check_output(
            args, stderr=subprocess.STDOUT, text=True, timeout=120
        )

    try:
        command(
            "docker",
            "create",
            "--name",
            name,
            "--network",
            "none",
            "--entrypoint",
            "sleep",
            item["image_id"],
            "infinity",
        )
        command("docker", "start", name)
        if (
            command("docker", "exec", name, "git", "rev-parse", "HEAD").strip()
            != item["base_commit"]
        ):
            raise ValueError("base revision differs from source inventory")
        for patch in ("test", "fix"):
            digest = command(
                "docker", "exec", name, "sha256sum", f"/tmp/{patch}.patch"
            ).split()[0]
            if digest != item[f"{patch}_patch_sha256"]:
                raise ValueError("embedded patch differs from source inventory")
            command(
                "docker",
                "exec",
                name,
                "git",
                "apply",
                "--whitespace=nowarn",
                "--ignore-whitespace",
                f"/tmp/{patch}.patch",
            )
        for f in files:
            path = destination / f["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                command("docker", "cp", name + ":/repo/" + f["path"], str(path))
            if not valid(path, f["sha256"]):
                raise ValueError(f"extracted source hash mismatch: {path}")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--instance-id", action="append")
    args = p.parse_args()
    inventory = json.loads(INVENTORY.read_text())["instances"]
    ids = args.instance_id or [x["instance_id"] for x in inventory]
    for iid in ids:
        item = next(x for x in inventory if x["instance_id"] == iid)
        extract(item, args.output / iid)
        print(iid, "verified", flush=True)


if __name__ == "__main__":
    main()
