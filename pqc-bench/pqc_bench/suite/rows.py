"""Reading the manifest and picking which instances to run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pqc_bench.taxonomy import pqc_relation
from pqc_bench.artifacts import resolve_row

def load_implementation_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if pqc_relation(row) != "implements":
                continue
            instance_id = row.get("instance_id")
            if not instance_id:
                raise SystemExit(f"{path}:{line_no}: implementation row has no instance_id")
            if instance_id in seen:
                raise SystemExit(f"{path}: duplicate implementation instance {instance_id}")
            seen.add(instance_id)
            rows.append(resolve_row(row, path))
    return sorted(rows, key=lambda row: row["instance_id"].lower())


def selected_rows(rows: list[dict[str, Any]], requested: list[str]) -> list[dict[str, Any]]:
    if not requested:
        return rows
    wanted = {item for value in requested for item in value.split(",") if item}
    by_id = {row["instance_id"]: row for row in rows}
    missing = sorted(wanted - set(by_id))
    if missing:
        raise SystemExit(f"Unknown/non-implementation instance(s): {', '.join(missing)}")
    return [row for row in rows if row["instance_id"] in wanted]
