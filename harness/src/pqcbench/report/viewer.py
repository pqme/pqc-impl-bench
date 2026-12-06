"""Self-contained HTML viewer for the imported dataset. Text is inserted with ``textContent``."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from pqcbench.dataset.issues import render_task_markdown
from pqcbench.dataset.loader import load_instances
from pqcbench.dataset.models import Instance
from pqcbench.grading.surface import diff_paths
from pqcbench.io_atomic import write_text

DIFF_PREVIEW_CHARS = 150_000
TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "viewer" / "viewer.html"


def _diff_info(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        preview = handle.read(DIFF_PREVIEW_CHARS)
    return {
        "path": str(path.resolve()),
        "size": size,
        "files": list(diff_paths(path)) if size else [],
        "preview": preview,
    }


def _target_groups(targets: tuple[str, ...]) -> list[list[Any]]:
    """Counts per parent case path, e.g. ``TestACVP/keyGen/TgID_1`` -> 25."""
    groups: Counter[str] = Counter()
    for target in targets:
        case = target.split("::", 1)[-1]
        groups[case.rsplit("/", 1)[0] if "/" in case else "(top level)"] += 1
    return [[name, count] for name, count in sorted(groups.items())]


def _instance_payload(instance: Instance, spec_docs: tuple[str, ...]) -> dict[str, Any]:
    metadata = json.loads(instance.metadata_path.read_text(encoding="utf-8"))
    return {
        "id": instance.instance_id,
        "repo": instance.repo,
        "title": instance.title,
        "pr_url": instance.pr_url,
        "base_commit": instance.base_commit,
        "language": instance.language,
        "validated_at": instance.validation.validated_at,
        "parser": instance.execution.parser,
        "test_command": instance.execution.test_command,
        "base_image": instance.execution.base_image,
        "recipe_digest": instance.execution.recipe_digest,
        "grading": vars(instance.grading),
        "counts": instance.validation.counts,
        "spec_docs": list(spec_docs),
        "pr_body": str(metadata.get("pr_body") or ""),
        "tasks": {
            "correctness": render_task_markdown(instance.issue),
            "conformance": render_task_markdown(instance.acvp_issue),
        },
        "f2p": list(instance.fail_to_pass),
        "p2p": list(instance.pass_to_pass),
        "groups": _target_groups(instance.graded_tests),
        "diffs": {
            "patch.diff": _diff_info(instance.patch_path),
            "test_patch.diff": _diff_info(instance.test_patch_path),
            "acvp_patch.diff": _diff_info(instance.acvp_patch_path),
        },
    }


def build_viewer(instances_dir: Path, spec_map: dict[str, tuple[str, ...]], out: Path) -> int:
    instances = load_instances(instances_dir)
    payload = [_instance_payload(i, spec_map.get(i.instance_id, ())) for i in instances]
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
    write_text(out, html)
    return len(instances)
