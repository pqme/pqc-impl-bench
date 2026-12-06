"""Split ``instances.jsonl`` into ``data/instances/<id>/`` (metadata.json + patch files).

Patches are stored as files because a test patch can be ~200 MB. Re-running replaces the split.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pqcbench.io_atomic import sha256_file, write_json, write_text

PATCH_FIELDS = {
    "patch": "patch.diff",
    "test_patch": "test_patch.diff",
    "acvp_patch": "acvp_patch.diff",
}
IMPORT_RECORD = "IMPORT.json"


class DatasetImportError(ValueError):
    """The source dataset is malformed."""


def _check_row(row: Any, line_number: int) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise DatasetImportError(f"line {line_number}: not a JSON object")
    instance_id = row.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id or "/" in instance_id:
        raise DatasetImportError(f"line {line_number}: bad instance_id {instance_id!r}")
    for field in ("patch", "test_patch"):
        if not isinstance(row.get(field), str) or not row[field]:
            raise DatasetImportError(f"{instance_id}: missing {field}")
    if not isinstance(row.get("acvp_patch", ""), str):
        raise DatasetImportError(f"{instance_id}: acvp_patch is not a string")
    return row


def import_dataset(source: Path, dest: Path) -> list[str]:
    """Split ``source`` into ``dest``; returns the imported instance ids in file order."""
    staging = dest.with_name(dest.name + ".importing")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    imported: list[str] = []
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = _check_row(json.loads(line), line_number)
            instance_id = row["instance_id"]
            if instance_id in imported:
                raise DatasetImportError(f"duplicate instance_id {instance_id}")
            directory = staging / instance_id
            for field, file_name in PATCH_FIELDS.items():
                write_text(directory / file_name, row.pop(field, "") or "")
            write_json(directory / "metadata.json", row)
            imported.append(instance_id)
            del row

    write_json(
        staging / IMPORT_RECORD,
        {
            "source": str(source),
            "source_bytes": source.stat().st_size,
            "source_sha256": sha256_file(source),
            "instances": imported,
            "imported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
    )
    # Swap the finished split into place so a crash never leaves a half-written dataset.
    if dest.exists():
        old = dest.with_name(dest.name + ".previous")
        if old.exists():
            shutil.rmtree(old)
        dest.rename(old)
        staging.rename(dest)
        shutil.rmtree(old)
    else:
        staging.rename(dest)
    return imported
