"""Agent images: the scrubbed task image plus a portable OpenHands agent server.

The published agent-server binary needs glibc 2.36, newer than some task images, so the
runtime is built once (standalone Python, wheels for glibc >= 2.28) into a shared image and
copied into each task image as ``/agent-server``. Nothing in the task's own toolchain changes.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pqcbench.images.tags import agent_ref, slug
from pqcbench.images.task_image import (
    DOCKER_DIR,
    INSTANCE_LABEL,
    MANAGED,
    ImageError,
    TaskImage,
    config_changes,
    docker,
    scrub_sha256,
)

OPENHANDS_VERSION = "1.62.0"
RUNTIME_PYTHON = "3.12"
RUNTIME_IMAGE = f"pqcbench/agent-runtime:openhands-{OPENHANDS_VERSION}-py{RUNTIME_PYTHON}"
SHARED_LABEL = "pqcbench.shared"  # kept across instances; never removed by instance cleanup
AGENT_DIR = DOCKER_DIR / "agent"
TOOL_MODULE = "pqcbench_spec_search"
SERVER_PYTHON = "/agent-server/.venv/bin/python"
SITE_PACKAGES = f"/agent-server/.venv/lib/python{RUNTIME_PYTHON}/site-packages"
FRESH_GIT = AGENT_DIR / "fresh_git.sh"
# The agent must see exactly one commit, no reflog, no nested repositories and a clean tree.
FRESH_GIT_PROBE = (
    'set -e; test "$(git rev-list --all | wc -l | tr -d " ")" = 1; '
    'test -z "$(git reflog show --all 2>/dev/null)"; '
    'test -z "$(find . -mindepth 2 -name .git -print -quit)"; '
    'test -z "$(git status --porcelain)"'
)


@dataclass(frozen=True)
class AgentImage:
    ref: str
    image_id: str
    workdir: str


def _image_id(ref: str) -> str:
    return docker("image", "inspect", "--format", "{{.Id}}", ref, check=False).strip()


def ensure_agent_runtime() -> str:
    """Build the shared runtime image once; returns its image ID."""
    found = _image_id(RUNTIME_IMAGE)
    if found:
        return found
    name = "pqcbench-agent-runtime-build"
    docker("rm", "-f", name, check=False)
    try:
        docker(
            "run", "--platform", "linux/amd64", "--name", name,
            "-v", f"{AGENT_DIR}:/build:ro", "python:3.12-slim",
            "sh", "/build/build_runtime.sh", OPENHANDS_VERSION, RUNTIME_PYTHON,
            timeout=3600,
        )  # fmt: skip
        docker(
            "commit",
            "--change", f"LABEL {SHARED_LABEL}=1",
            "--change", f"LABEL pqcbench.agent-runtime=openhands-{OPENHANDS_VERSION}",
            name, RUNTIME_IMAGE,
        )  # fmt: skip
    finally:
        docker("rm", "-f", name, check=False)
    return _image_id(RUNTIME_IMAGE)


def runtime_lock() -> str:
    """The runtime's ``pip freeze``, recorded in the run manifest."""
    return docker(
        "run", "--rm", "--network", "none", "--entrypoint", "cat",
        RUNTIME_IMAGE, "/agent-server/requirements.lock",
    )  # fmt: skip


def _tool_sha256() -> str:
    return hashlib.sha256((AGENT_DIR / f"{TOOL_MODULE}.py").read_bytes()).hexdigest()


def _fresh_git_sha256() -> str:
    return hashlib.sha256(FRESH_GIT.read_bytes()).hexdigest()


def check_fresh_git(ref: str, workdir: str) -> None:
    """Fail closed unless the agent image's repository has no history beyond one commit."""
    proc = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", "-w", workdir,
         ref, "-c", FRESH_GIT_PROBE],
        capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    if proc.returncode != 0:
        raise ImageError(f"{ref} still exposes git history: {proc.stderr.strip()[-400:]}")


def _copy_between(source: str, target: str, path: str) -> None:
    """``docker cp source:path`` into ``target:/`` through a tar stream."""
    out = subprocess.Popen(["docker", "cp", f"{source}:{path}", "-"], stdout=subprocess.PIPE)
    into = subprocess.run(
        ["docker", "cp", "-", f"{target}:/"], stdin=out.stdout, capture_output=True, timeout=1800
    )
    assert out.stdout is not None
    out.stdout.close()
    if out.wait() != 0 or into.returncode != 0:
        raise ImageError(f"copying {path} into the agent image failed: {into.stderr.decode()}")


def build_agent_image(instance_id: str, task: TaskImage) -> AgentImage:
    """Build (or reuse) the agent image for this instance from its scrubbed task image."""
    runtime_id = ensure_agent_runtime()
    version = (
        f"{OPENHANDS_VERSION}-{runtime_id.split(':')[-1][:8]}-{_tool_sha256()[:8]}"
        f"-{_fresh_git_sha256()[:8]}"
    )
    ref = agent_ref(instance_id, task.source_id, scrub_sha256(), version)
    config = json.loads(docker("image", "inspect", "--format", "{{json .Config}}", task.ref))
    workdir = config.get("WorkingDir") or "/"
    existing = _image_id(ref)
    if existing:
        check_fresh_git(ref, workdir)
        return AgentImage(ref, existing, workdir)
    labels = ["--label", f"{MANAGED}=1", "--label", f"{INSTANCE_LABEL}={instance_id}"]
    name, source = f"pqcbench-agentimg-{slug(instance_id)}", f"pqcbench-agentrt-{slug(instance_id)}"
    for stale in (name, source):
        docker("rm", "-f", stale, check=False)
    try:
        # Grading keeps the scrubbed task image; only the agent's copy loses its history.
        docker(
            "run", "--name", name, *labels, "--network", "none", "--entrypoint", "sh",
            "-w", workdir, task.ref, "-c", FRESH_GIT.read_text(), timeout=1800,
        )  # fmt: skip
        docker("create", "--name", source, *labels, "--network", "none", RUNTIME_IMAGE)
        _copy_between(source, name, "/agent-server")
        with tempfile.TemporaryDirectory(prefix="pqcbench-tool-") as tmp:
            module = Path(tmp) / f"{TOOL_MODULE}.py"
            shutil.copy(AGENT_DIR / module.name, module)
            # Into the runtime's own site-packages, so the agent's shell environment is unchanged.
            docker("cp", str(module), f"{name}:{SITE_PACKAGES}/{module.name}")
        docker(
            "commit",
            "--change", f"LABEL pqcbench.agent-runtime={runtime_id}",
            "--change", f"LABEL pqcbench.openhands={OPENHANDS_VERSION}",
            *config_changes(config),
            name, ref,
        )  # fmt: skip
    finally:
        docker("rm", "-f", name, source, check=False)
    check_fresh_git(ref, workdir)
    return AgentImage(ref, _image_id(ref), workdir)
