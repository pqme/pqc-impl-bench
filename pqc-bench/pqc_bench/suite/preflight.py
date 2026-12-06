"""Everything checked before the first test runs."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from pqc_bench.docker_runner import image_tag

from pqc_bench.loader import prepare_workdir

from pqc_bench.paths import DOCKERFILE_TEMPLATE

from pqc_bench.paths import ROOT

from pqc_bench.recipes import get_recipe

from pqc_bench.recipes import recipe_digest

from .config import SCOPE_NOTES

from .helpers import run_capture, slug

def docker_image_exists(tag: str) -> bool:
    return run_capture(["docker", "image", "inspect", tag]).returncode == 0


def default_ghcr_image() -> str:
    proc = run_capture(["git", "-C", str(ROOT), "config", "--get", "remote.origin.url"])
    remote = proc.stdout.strip()
    match = re.search(r"github\.com(?::|/)([^/]+)/", remote)
    owner = match.group(1).lower() if match else "anonymous-artifact-owner"
    return f"ghcr.io/{owner}/pqc-bench"


def ghcr_auth_configured() -> bool:
    config_path = Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker")) / "config.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    auths = config.get("auths") or {}
    helpers = config.get("credHelpers") or {}
    return "ghcr.io" in auths or "ghcr.io" in helpers or bool(config.get("credsStore"))


def shell_syntax_error(command: str) -> str | None:
    proc = run_capture(["bash", "-n", "-c", command])
    return None if proc.returncode == 0 else proc.stderr.strip()


def preflight(
    rows: list[dict[str, Any]], jsonl: Path, skip_build: bool, push: bool, ghcr_image: str
) -> list[dict[str, Any]]:
    if not jsonl.exists():
        raise SystemExit(f"Dataset not found: {jsonl}")
    docker = run_capture(["docker", "info"])
    if docker.returncode != 0:
        raise SystemExit("Docker daemon is not ready:\n" + docker.stderr.strip())
    if push:
        if not ghcr_image.startswith("ghcr.io/") or "/" not in ghcr_image[8:]:
            raise SystemExit(f"Invalid GHCR image prefix: {ghcr_image}")
        if not ghcr_auth_configured():
            raise SystemExit(
                "No GHCR Docker login found. Run: echo \"$CR_PAT\" | docker login "
                "ghcr.io -u <github-user> --password-stdin"
            )

    plan: list[dict[str, Any]] = []
    errors: list[str] = []
    for row in rows:
        instance_id = row["instance_id"]
        recipe = get_recipe(row["repo"], instance_id)
        if not recipe.full_test_command:
            errors.append(f"{instance_id}: full_test_command is not configured")
            continue
        for label, command in (("focused", recipe.test_command), ("broad", recipe.full_test_command)):
            syntax = shell_syntax_error(command)
            if syntax:
                errors.append(f"{instance_id} {label}: invalid bash syntax: {syntax}")
        tag = image_tag(instance_id)
        if skip_build and not docker_image_exists(tag):
            errors.append(f"{instance_id}: --skip-build requested but {tag} is absent")
        try:
            with tempfile.TemporaryDirectory(prefix=f"pqc-preflight-{slug(instance_id)}-", dir="/tmp") as temp:
                prepare_workdir(row, recipe, Path(temp), DOCKERFILE_TEMPLATE)
        except (Exception, SystemExit) as exc:  # collect split/patch/context failures
            errors.append(f"{instance_id}: build-context preparation failed: {exc}")
        digest = recipe_digest(recipe)
        immutable = f"{ghcr_image}:{slug(instance_id)}-{row['base_commit'][:12]}-{digest.split(':', 1)[1]}"
        plan.append(
            {
                "instance_id": instance_id,
                "repo": row["repo"],
                "number": row["number"],
                "base_commit": row["base_commit"],
                "local_image": tag,
                "ghcr_tags": [immutable, f"{ghcr_image}:{slug(instance_id)}-latest"],
                "recipe_digest": digest,
                "focused_command": recipe.test_command,
                "broad_command": recipe.full_test_command,
                "scope_note": SCOPE_NOTES.get(instance_id, ""),
            }
        )
    if errors:
        raise SystemExit("Preflight failed:\n- " + "\n- ".join(errors))
    return plan
