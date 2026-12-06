"""Thin wrappers around `docker build` and `docker run`."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path


def image_tag(instance_id: str) -> str:
    """The image name for an instance. Docker requires lowercase [a-z0-9._-].

    Shared so every entry point resolves the same image. Kept here rather than
    in a script because a second copy that drifted would silently point one
    tool at an image another tool never built.
    """
    slug = re.sub(r"[^a-z0-9._-]", "-", instance_id.lower())
    return f"pqc-bench/{slug}:v0"


def build_image(workdir: Path, tag: str) -> None:
    print(f"[build] docker build -t {tag} {workdir}")
    subprocess.run(["docker", "build", "-t", tag, str(workdir)], check=True)


def verify_image_patches(workdir: Path, tag: str) -> None:
    """Reject a reused image whose embedded patches differ from ``workdir``."""
    expected = {
        f"/tmp/{name}": hashlib.sha256((workdir / name).read_bytes()).hexdigest()
        for name in ("test.patch", "fix.patch")
    }
    proc = subprocess.run(
        [
            "docker", "run", "--rm", tag, "sha256sum",
            "/tmp/test.patch", "/tmp/fix.patch",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "sha256sum failed"
        raise RuntimeError(
            f"cannot verify patches embedded in Docker image {tag}: {detail}. "
            "Rebuild without --skip-build."
        )
    actual = {}
    for line in proc.stdout.splitlines():
        digest, path = line.split(maxsplit=1)
        actual[path.lstrip("*")] = digest
    stale = [path for path, digest in expected.items() if actual.get(path) != digest]
    if stale:
        names = ", ".join(Path(path).name for path in stale)
        raise RuntimeError(
            f"stale Docker image {tag}: embedded {names} do not match the "
            "staged frozen patches. Rebuild without --skip-build."
        )


def run_phase(
    tag: str,
    name: str,
    pre_cmd: str,
    test_cmd: str,
    workdir: Path,
) -> tuple[int, str]:
    """Run one test phase in a fresh container. Returns (exit_code, log_text)."""
    full_cmd = f"{pre_cmd} && {test_cmd}" if pre_cmd else test_cmd
    print(f"[run:{name}] docker run --rm {tag} bash -c '{full_cmd[:90]}...'")
    proc = subprocess.run(
        ["docker", "run", "--rm", tag, "bash", "-c", full_cmd],
        capture_output=True,
        text=True,
    )
    log_text = (
        f"=== exit_code: {proc.returncode}\n"
        f"=== stdout ===\n{proc.stdout}\n"
        f"=== stderr ===\n{proc.stderr}\n"
    )
    (workdir / f"{name}.log").write_text(log_text, encoding="utf-8")
    print(f"[run:{name}] exit={proc.returncode}, log → {workdir / f'{name}.log'}")
    return proc.returncode, log_text
