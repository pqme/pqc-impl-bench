"""Load instances from ``data/instances/<id>/``; any broken invariant is an error."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pqcbench.dataset.issues import IssueError, parse_task
from pqcbench.dataset.models import Execution, Grading, Instance, Validation

_HEX = re.compile(r"[0-9a-fA-F]{7,64}")
_PINNED_IMAGE = re.compile(
    r"^[a-z0-9][a-z0-9._/-]*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?@sha256:[0-9a-f]{64}$"
)
_COMMIT_FIELDS = ("mergeCommitOid", "head_commit", "origin_commit", "headRefOid")

# R2 = base + test patch, R3 = base + test patch + gold patch.
F2P_CATEGORIES = ("R2_NOT_RUN_TO_R3_PASS", "R2_FAIL_TO_R3_PASS")
P2P_CATEGORIES = ("R2_PASS_TO_R3_PASS",)


class DatasetError(ValueError):
    """An instance violates an invariant the harness relies on."""


def _require(row: dict[str, Any], key: str, where: Path) -> Any:
    value = row.get(key)
    if value in (None, "", []):
        raise DatasetError(f"{where}: missing required field {key!r}")
    return value


def _commit_list(row: dict[str, Any], base_commit: str) -> tuple[str, ...]:
    commits = [
        row[k] for k in _COMMIT_FIELDS if isinstance(row.get(k), str) and _HEX.fullmatch(row[k])
    ]
    unique = dict.fromkeys(c.lower() for c in commits if c.lower() != base_commit.lower())
    return tuple(unique)


def parse_instance(instance_dir: Path) -> Instance:
    """Build an :class:`Instance` from one split instance directory."""
    metadata_path = instance_dir / "metadata.json"
    row = json.loads(metadata_path.read_text(encoding="utf-8"))

    instance_id = str(_require(row, "instance_id", metadata_path))
    if instance_id != instance_dir.name:
        raise DatasetError(f"{metadata_path}: instance_id {instance_id!r} != directory name")
    base_commit = str(_require(row, "base_commit", metadata_path))
    if not _HEX.fullmatch(base_commit):
        raise DatasetError(f"{metadata_path}: base_commit is not a hex SHA")

    bench = _require(row, "pqc_bench", metadata_path)
    execution = _require(bench, "execution", metadata_path)
    grading = _require(bench, "grading", metadata_path)
    base_image = str(_require(execution, "base_image", metadata_path))
    if not (_PINNED_IMAGE.fullmatch(base_image) or re.fullmatch(r"sha256:[0-9a-f]{64}", base_image)):
        raise DatasetError(f"{metadata_path}: base_image is not pinned by digest: {base_image!r}")

    fail_to_pass = tuple(str(t) for t in _require(row, "FAIL_TO_PASS", metadata_path))
    pass_to_pass = tuple(str(t) for t in row.get("PASS_TO_PASS") or [])
    if len(set(fail_to_pass)) != len(fail_to_pass) or len(set(pass_to_pass)) != len(pass_to_pass):
        raise DatasetError(f"{metadata_path}: duplicate grading targets")
    if set(fail_to_pass) & set(pass_to_pass):
        raise DatasetError(f"{metadata_path}: targets in both FAIL_TO_PASS and PASS_TO_PASS")
    categories = {
        str(k): tuple(str(t) for t in v) for k, v in (bench.get("categories") or {}).items()
    }
    for name, targets, allowed in (
        ("FAIL_TO_PASS", fail_to_pass, F2P_CATEGORIES),
        ("PASS_TO_PASS", pass_to_pass, P2P_CATEGORIES),
    ):
        source = {t for c in allowed for t in categories.get(c, ())}
        stray = set(targets) - source
        if stray:
            raise DatasetError(f"{metadata_path}: {len(stray)} {name} targets not in {allowed}")

    try:
        issue = parse_task(row.get("issue"), f"{instance_id}.issue")
        acvp_issue = parse_task(row.get("acvp_issue"), f"{instance_id}.acvp_issue")
    except IssueError as exc:
        raise DatasetError(str(exc)) from exc

    paths = {name: instance_dir / f"{name}.diff" for name in ("patch", "test_patch", "acvp_patch")}
    for name in ("patch", "test_patch"):
        if not paths[name].is_file() or paths[name].stat().st_size == 0:
            raise DatasetError(f"{instance_dir}: missing or empty {name}.diff")
    if not paths["acvp_patch"].is_file():
        raise DatasetError(f"{instance_dir}: missing acvp_patch.diff (may be empty, not absent)")

    return Instance(
        instance_id=instance_id,
        repo=str(_require(row, "repo", metadata_path)),
        number=str(row.get("number", "")),
        title=str(row.get("title", "")),
        pr_url=str(row.get("prUrl", "")),
        base_commit=base_commit.lower(),
        # The curated task language takes precedence over diff-based detection.
        language=str(row.get("primaryLanguage") or row.get("prPrimaryLanguage") or "Unknown"),
        fail_to_pass=fail_to_pass,
        pass_to_pass=pass_to_pass,
        execution=Execution(
            test_command=str(_require(execution, "test_command", metadata_path)),
            parser=str(_require(bench, "parser", metadata_path)),
            base_image=base_image,
            recipe_digest=str(_require(execution, "recipe_digest", metadata_path)),
        ),
        grading=Grading(
            mode=str(_require(grading, "mode", metadata_path)),
            reference=str(_require(grading, "reference", metadata_path)),
            reference_sha256=str(_require(grading, "reference_sha256", metadata_path)),
            adapter=str(_require(grading, "adapter", metadata_path)),
        ),
        validation=Validation(
            validated_at=str(bench.get("validated_at", "")),
            language=str(bench.get("language", "")),
            counts={str(k): int(v) for k, v in (bench.get("counts") or {}).items()},
            categories=categories,
        ),
        issue=issue,
        acvp_issue=acvp_issue,
        patch_path=paths["patch"],
        test_patch_path=paths["test_patch"],
        acvp_patch_path=paths["acvp_patch"],
        metadata_path=metadata_path,
        forbidden_commits=_commit_list(row, base_commit),
    )


def load_instances(instances_dir: Path, *, only: Iterable[str] = ()) -> list[Instance]:
    """Load every instance (or the named subset), sorted by instance_id."""
    if not instances_dir.is_dir():
        raise DatasetError(f"{instances_dir} not found; run `pqcbench data import` first")
    wanted = set(only)
    directories = sorted(p for p in instances_dir.iterdir() if (p / "metadata.json").is_file())
    if wanted:
        unknown = wanted - {p.name for p in directories}
        if unknown:
            raise DatasetError(f"unknown instance ids: {sorted(unknown)}")
        directories = [p for p in directories if p.name in wanted]
    return [parse_instance(p) for p in directories]
