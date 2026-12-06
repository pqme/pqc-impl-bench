"""Build the scrubbed task image for one instance, probe it for leaks, and clean up.

The task image is the dataset's source image with the gold and test patches removed, git
reduced to the base commit, and (for Cargo instances) the crate cache filled. It is built by
``docker create`` / ``exec`` / ``commit`` so no build cache is left behind. Every container
and image the harness creates carries ``pqcbench.instance`` so cleanup never touches others.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from pqcbench.dataset.models import Instance
from pqcbench.grading.surface import iter_diff_paths
from pqcbench.images.tags import slug, task_base_ref
from pqcbench.io_atomic import sha256_file
from pqcbench.paths import HARNESS_ROOT

DOCKER_DIR = HARNESS_ROOT / "docker"
MANAGED = "pqcbench.managed"
INSTANCE_LABEL = "pqcbench.instance"
BASE_IMAGE_LABEL = "pqcbench.base-image-id"  # read by the pqc-bench runner
_INDEX = re.compile(r"^index ([0-9a-f]{7,64})\.\.([0-9a-f]{7,64})")
_NULL = re.compile(r"^0+$")


# Gold post-image blobs the leak probe may find because the base commit's own history already
# contains them, so the agent can read them anyway. Keyed by instance, then (blob, path). The
# probe still requires each one to be in HEAD's history at that path, and the entry must match
# the gold patch, so a stale or wider exception fails instead of hiding a leak.
PROBE_ALLOWED_GOLD_BLOBS: dict[str, dict[tuple[str, str], str]] = {
    "openssl__openssl-26715-b": {
        ("87a84e9c21", "providers/common/include/prov/proverr.h"): (
            "Generated header; the gold change is only the copyright year (2020-2024 -> "
            "2020-2025). The same blob is in the base history at 63790fb745 (ML-DSA range)."
        ),
    },
}


class ImageError(RuntimeError):
    pass


def docker(*args: str, check: bool = True, timeout: float | None = None) -> str:
    try:
        proc = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ImageError(f"docker {args[0]}: {exc}") from exc
    if check and proc.returncode != 0:
        raise ImageError(f"docker {' '.join(args[:3])} failed: {proc.stderr.strip()[-800:]}")
    return proc.stdout


def scrub_sha256() -> str:
    return sha256_file(DOCKER_DIR / "scrub.sh")[:16]


def needs_cargo_prefetch(instance: Instance) -> bool:
    return "cargo " in instance.execution.test_command


def _post_image_blobs(lines: Iterable[str]) -> Iterator[tuple[str, str | None]]:
    """(post-image blob, path) for each file a diff creates or changes."""
    path = None
    for line in lines:
        if line.startswith("diff --git "):
            path = line.rstrip("\n").split(" b/", 1)[-1] if " b/" in line else None
        elif (match := _INDEX.match(line)) and not _NULL.match(match.group(2)):
            yield match.group(2), path


def _read_lines(path: Path) -> Iterator[str]:
    with path.open(encoding="utf-8", errors="replace") as handle:
        yield from handle


@dataclass(frozen=True)
class ProbeResult:
    checks: dict[str, tuple[bool, str]]

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(ok for ok, _ in self.checks.values())

    def failures(self) -> list[str]:
        return [f"{name}: {detail}" for name, (ok, detail) in self.checks.items() if not ok]


def parse_probe(output: str) -> ProbeResult:
    checks = {}
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            checks[parts[0]] = (parts[1] == "ok", parts[2])
    return ProbeResult(checks)


EXPECTED_CHECKS = frozenset(
    {
        "patch_files",
        "head_is_base",
        "no_refs",
        "empty_reflog",
        "only_head_history",
        "no_unreachable_commits",
        "no_forbidden_commits",
        "no_gold_blobs",
        "allowed_gold_in_history",
        "no_test_blobs",
        "gold_not_in_worktree",
        "no_secrets_in_env",
    }
)


def write_probe_inputs(instance: Instance, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    gold = list(_post_image_blobs(_read_lines(instance.patch_path)))
    if instance.has_acvp_patch:
        gold += list(_post_image_blobs(_read_lines(instance.acvp_patch_path)))
    allowed = PROBE_ALLOWED_GOLD_BLOBS.get(instance.instance_id, {})
    stale = set(allowed) - set(gold)
    if stale:
        raise ImageError(f"probe allowlist does not match the gold patch: {sorted(stale)}")
    (directory / "gold_blobs.txt").write_text(
        "".join(f"{b}\n" for b, p in gold if (b, p) not in allowed)
    )
    (directory / "allowed_gold_blobs.txt").write_text(
        "".join(f"{b}\t{p}\n" for b, p in sorted(allowed))
    )
    (directory / "gold_files.txt").write_text("".join(f"{b}\t{p}\n" for b, p in gold if p))
    (directory / "test_blobs.txt").write_text(
        "".join(f"{b}\n" for b, _ in _post_image_blobs(_read_lines(instance.test_patch_path)))
    )
    (directory / "commits.txt").write_text("".join(f"{c}\n" for c in instance.forbidden_commits))


def config_changes(config: dict) -> list[str]:
    """``docker commit`` changes that restore the source image's entrypoint and command.

    The scrub container runs with ``--entrypoint sleep``; ``ENTRYPOINT []`` does not clear that
    on commit, but ``ENTRYPOINT [""]`` does (Docker treats it as no entrypoint).
    """
    entrypoint, cmd = config.get("Entrypoint") or [""], config.get("Cmd") or []
    return [
        "--change",
        f"ENTRYPOINT {json.dumps(entrypoint)}",
        "--change",
        f"CMD {json.dumps(cmd)}",
    ]


def _launch_config(ref: str) -> tuple[list[str], list[str]]:
    config = json.loads(docker("image", "inspect", "--format", "{{json .Config}}", ref))
    entrypoint = [x for x in (config.get("Entrypoint") or []) if x != ""]
    return entrypoint, list(config.get("Cmd") or [])


def _restore_config_changes(source: str) -> list[str]:
    return config_changes(
        json.loads(docker("image", "inspect", "--format", "{{json .Config}}", source))
    )


@dataclass(frozen=True)
class TaskImage:
    ref: str
    image_id: str
    source_id: str


def build_task_image(instance: Instance, source: str, base_image_id: str) -> TaskImage:
    """Build (or reuse) the task image from a locally present source image."""
    iid = instance.instance_id
    ref = task_base_ref(iid, base_image_id, scrub_sha256())
    existing = docker("image", "inspect", "--format", "{{.Id}}", ref, check=False).strip()
    if existing and _launch_config(ref) == _launch_config(source):
        return TaskImage(ref, existing, base_image_id)
    if existing:  # built before the entrypoint fix: it still carries the scrub container's sleep
        docker("image", "rm", "-f", ref, check=False)
    labels = ["--label", f"{MANAGED}=1", "--label", f"{INSTANCE_LABEL}={iid}"]
    name = f"pqcbench-scrub-{slug(iid)}"
    docker("rm", "-f", name, check=False)
    with tempfile.TemporaryDirectory(prefix="pqcbench-scrub-") as tmp:
        mount = Path(tmp)
        shutil.copy(DOCKER_DIR / "scrub.sh", mount / "scrub.sh")
        prefetch = needs_cargo_prefetch(instance)
        if prefetch:
            patches = mount / "patches"
            patches.mkdir()
            shutil.copy(DOCKER_DIR / "prefetch_cargo.sh", mount / "prefetch_cargo.sh")
            shutil.copy(instance.patch_path, patches / "fix.patch")
            shutil.copy(instance.test_patch_path, patches / "test.patch")
            touched = set()
            for patch in (instance.patch_path, instance.test_patch_path):
                touched.update(iter_diff_paths(_read_lines(patch)))
            (patches / "paths.txt").write_text("".join(f"{p}\n" for p in sorted(touched)))
        docker(
            "create",
            "--name",
            name,
            *labels,
            "--network",
            "bridge" if prefetch else "none",
            "-v",
            f"{mount}:/pqcbench:ro",
            "--entrypoint",
            "sleep",
            source,
            "infinity",
        )
        try:
            docker("start", name)
            if prefetch:
                docker(
                    "exec",
                    name,
                    "sh",
                    "/pqcbench/prefetch_cargo.sh",
                    instance.base_commit,
                    timeout=3600,
                )
                docker("network", "disconnect", "bridge", name)
            docker("exec", name, "sh", "/pqcbench/scrub.sh", instance.base_commit, timeout=3600)
            docker("stop", "-t", "1", name)
            docker(
                "commit",
                *_restore_config_changes(source),
                "--change",
                f"LABEL {BASE_IMAGE_LABEL}={base_image_id}",
                "--change",
                f"LABEL {MANAGED}=1",
                "--change",
                f"LABEL {INSTANCE_LABEL}={iid}",
                "--change",
                f"LABEL pqcbench.cargo-prefetch={'1' if prefetch else '0'}",
                name,
                ref,
            )
        finally:
            docker("rm", "-f", name, check=False)
    if _launch_config(ref) != _launch_config(source):
        raise ImageError(f"{ref} does not keep the source image's entrypoint and command")
    image_id = docker("image", "inspect", "--format", "{{.Id}}", ref).strip()
    return TaskImage(ref, image_id, base_image_id)


def probe_task_image(instance: Instance, image: str) -> ProbeResult:
    """Run the leak probe in a network-less container; every check must pass."""
    with tempfile.TemporaryDirectory(prefix="pqcbench-probe-") as tmp:
        mount = Path(tmp)
        shutil.copy(DOCKER_DIR / "probe.sh", mount / "probe.sh")
        write_probe_inputs(instance, mount / "probe")
        output = docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--label",
            f"{MANAGED}=1",
            "--label",
            f"{INSTANCE_LABEL}={instance.instance_id}",
            "-v",
            f"{mount}:/pqcbench:ro",
            "--entrypoint",
            "sh",
            image,
            "/pqcbench/probe.sh",
            instance.base_commit,
            timeout=1800,
        )
    result = parse_probe(output)
    missing = EXPECTED_CHECKS - set(result.checks)
    if missing:
        result.checks.update({name: (False, "check did not run") for name in sorted(missing)})
    return result


def _ids(*args: str) -> list[str]:
    return [line for line in docker(*args, check=False).split() if line]


def cleanup_instance(instance_id: str, extra_images: Sequence[str] = ()) -> list[str]:
    """Remove this instance's containers, task/agent images and the given source images."""
    removed = []
    label = f"label={INSTANCE_LABEL}={instance_id}"
    containers = _ids("ps", "-aq", "--filter", label)
    if containers:
        docker("rm", "-f", *containers, check=False)
        removed += containers
    for image in _ids("images", "-q", "--filter", label) + list(extra_images):
        if docker("image", "rm", "-f", image, check=False) is not None:
            removed.append(image)
    return removed


def reap_leftovers() -> list[str]:
    """Remove everything a crashed run left behind (only harness-labelled objects)."""
    removed = []
    containers = _ids("ps", "-aq", "--filter", f"label={MANAGED}=1")
    if containers:
        docker("rm", "-f", *containers, check=False)
        removed += containers
    for image in dict.fromkeys(_ids("images", "-q", "--filter", f"label={MANAGED}=1")):
        docker("image", "rm", "-f", image, check=False)
        removed.append(image)
    return removed
