"""Select a PR row from a dataset JSONL and stage build artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from pqc_bench.jsonl import iter_lines
from pqc_bench.artifacts import resolve_row

from pqc_bench.patching import build_patches
from pqc_bench.recipes import Recipe


def load_pr_row(jsonl_path: Path, instance_id: str | None = None) -> dict:
    """Return the row matching `instance_id`.

    If `instance_id` is None, the file must contain exactly one row (the
    single-instance convenience case).
    """
    if instance_id is not None:
        for line in _iter_rows(jsonl_path):
            row = json.loads(line)
            if row.get("instance_id") == instance_id:
                return resolve_row(row, jsonl_path)
        raise SystemExit(
            f"instance_id {instance_id!r} not found in {jsonl_path}"
        )

    row: dict | None = None
    for line in _iter_rows(jsonl_path):
        if row is not None:
            raise SystemExit(
                f"{jsonl_path} has multiple rows; pass --instance-id to pick one."
            )
        row = json.loads(line)
    if row is None:
        raise SystemExit(f"No PR row found in {jsonl_path}")
    return resolve_row(row, jsonl_path)


def _iter_rows(jsonl_path: Path):
    for line in iter_lines(jsonl_path):
        if line.strip():
            yield line


def prepare_workdir(
    row: dict,
    recipe: Recipe,
    workdir: Path,
    dockerfile_template: Path,
) -> None:
    """Write test.patch, fix.patch, and a rendered Dockerfile to `workdir`."""
    workdir.mkdir(parents=True, exist_ok=True)

    # Build fix/test patches via the language adapter selected by recipe.language
    # (pqc_bench.patching). Default is the dataset's file-level split as-is; Rust
    # re-derives a hunk-level split (it co-locates `#[cfg(test)]` with impl).
    fix_patch, test_patch = build_patches(row, recipe)

    # `git apply` rejects patches that don't end in a newline as "corrupt".
    if not test_patch.endswith("\n"):
        test_patch += "\n"
    if not fix_patch.endswith("\n"):
        fix_patch += "\n"
    (workdir / "test.patch").write_text(test_patch, encoding="utf-8")
    (workdir / "fix.patch").write_text(fix_patch, encoding="utf-8")

    template = dockerfile_template.read_text(encoding="utf-8")
    dockerfile = template.format(
        base_image=recipe.base_image,
        system_packages=" ".join(recipe.system_packages),
        repo_url=recipe.clone_url(row["repo"]),
        base_commit=row["base_commit"],
        build_steps=recipe.build_steps(),
    )
    (workdir / "Dockerfile").write_text(dockerfile, encoding="utf-8")
