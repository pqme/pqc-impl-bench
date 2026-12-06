"""Reusing a built image, and publishing it to GHCR."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .helpers import run_capture

def image_ready_for_suite(focused_dir: Path, focused_output: str) -> bool:
    """Whether the focused runner built or verified the intended local image."""
    return (focused_dir / "report.json").exists() or "[test] " in focused_output


def image_metadata(tag: str) -> dict[str, Any] | None:
    proc = run_capture(["docker", "image", "inspect", tag])
    if proc.returncode != 0:
        return None
    data = json.loads(proc.stdout)[0]
    return {
        "id": data.get("Id"),
        "repo_digests": data.get("RepoDigests") or [],
        "created": data.get("Created"),
        "size": data.get("Size"),
    }


def publish_image(local_tag: str, ghcr_tags: list[str], log_path: Path) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    with log_path.open("w", encoding="utf-8") as log:
        for remote_tag in ghcr_tags:
            tag_proc = subprocess.run(
                ["docker", "tag", local_tag, remote_tag], text=True, capture_output=True
            )
            log.write(f"$ docker tag {local_tag} {remote_tag}\n{tag_proc.stdout}{tag_proc.stderr}\n")
            if tag_proc.returncode != 0:
                attempts.append({"tag": remote_tag, "tag_exit": tag_proc.returncode, "push_exit": None})
                continue
            push_proc = subprocess.run(
                ["docker", "push", remote_tag], text=True, capture_output=True
            )
            log.write(f"$ docker push {remote_tag}\n{push_proc.stdout}{push_proc.stderr}\n")
            attempts.append({"tag": remote_tag, "tag_exit": 0, "push_exit": push_proc.returncode})
            print(f"[ghcr] {remote_tag}: exit={push_proc.returncode}", flush=True)
    return {"attempts": attempts, "ok": bool(attempts) and all(a["push_exit"] == 0 for a in attempts)}
