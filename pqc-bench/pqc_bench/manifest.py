"""Build the committed benchmark: one self-contained instance per line.

`instances.direct_pqc.implementations.nist_standard.jsonl` is the active curated,
*verified* benchmark — a superset of the source candidate row plus the harness result.
It is **generated** from the source by `promote` (never hand-edited), so the
source dataset stays the pristine candidate pool (input) and this file is the
output you evaluate against — SWE-bench task-dataset shape: task definition +
expected results in one row.

Each promoted row keeps every field of the source row, except:
  - `patch` / `test_patch` are replaced by the harness-*resolved* split actually
    applied (correct even for Rust's co-located tests),
  - `FAIL_TO_PASS` / `PASS_TO_PASS` are set to the verified results,
  - a `pqc_bench` block records validity, counts, phase sizes, recipe, and time.

For now the row is a full superset of the source (including the build-time blobs
`rawPullFiles` / `raw_patch`), but evaluation recognizes the complete `pqc_bench` validation metadata and uses the frozen `patch` / `test_patch` rather than rebuilding them.
`_DROP_FIELDS` is the hook to prune redundant provenance fields later.

Rows are keyed by `instance_id` and kept sorted for stable diffs.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from pqc_bench.jsonl import iter_jsonl
from pqc_bench.artifacts import REFERENCE

from pqc_bench.report import not_run_to_pass_targets, normalize_transition_names
from pqc_bench.model_visible_issue import load_issue_fields

MANIFEST = (
    Path(__file__).resolve().parent.parent
    / "instances.direct_pqc.implementations.nist_standard.jsonl"
)
# The companion set of candidates that were attempted but cannot be integrated
# (broken patch/base, dep rot, submodule-only changes, emulator-only firmware,
# …). Same shape as the benchmark — full source row + a `pqc_bench` block — but
# `valid: false` with a reason, so the curation decision is recorded, not
# re-discovered.
NOT_INTEGRABLE = Path(__file__).resolve().parent.parent / "not_integrable.jsonl"

# Source fields to omit from the benchmark row. Empty for now — keep the full
# superset; later we can prune redundant build-time blobs, e.g.:
#   _DROP_FIELDS = ("rawPullFiles", "raw_patch")
_DROP_FIELDS: tuple[str, ...] = ()


def _upsert(manifest: Path, entry: dict) -> Path:
    """Insert/replace `entry` (keyed by instance_id), keeping the file sorted."""
    rows: dict[str, dict] = {}
    if manifest.exists():
        for existing in iter_jsonl(manifest, resolve_artifacts=False):
            if REFERENCE in existing:
                raise ValueError("Restore a compact manifest before updating it")
            rows[existing["instance_id"]] = existing
    rows[entry["instance_id"]] = entry
    tmp = manifest.with_name(manifest.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as output:
        for key in sorted(rows):
            output.write(json.dumps(rows[key], ensure_ascii=False) + "\n")
    tmp.replace(manifest)
    return manifest


def record_failure(
    row: dict,
    stage: str,
    reason_code: str,
    reason: str,
    manifest: Path = NOT_INTEGRABLE,
) -> Path:
    """Record an attempted-but-not-integrable candidate in `not_integrable.jsonl`.

    `row` is the source candidate row (kept as-is); a `pqc_bench` block marks it
    invalid with the failing `stage` ("setup" | "build" | …), a short
    `reason_code`, and a human `reason`.
    """
    entry = {k: v for k, v in row.items() if k not in _DROP_FIELDS}
    entry["pqc_bench"] = {
        "valid": False,
        "stage": stage,
        "reason_code": reason_code,
        "reason": reason,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return _upsert(manifest, entry)


def promote(
    row: dict,
    summary: dict,
    fix_patch: str,
    test_patch: str,
    parser: str,
    language: str,
    manifest: Path = MANIFEST,
    execution: dict | None = None,
) -> Path:
    """Write a verified instance into the benchmark (insert or replace).

    `row` is the source candidate row; `summary` is `report.write_report`'s
    output; `fix_patch`/`test_patch` are the resolved patches actually applied.
    `execution` carries the test command, recipe fingerprint, and optional
    verified GHCR reference as base_image. Build-parent and phase-control metadata remain
    internal; pass None only for legacy re-freezes where execution is unavailable.
    """
    if row.get("pqc_bench", {}).get("grading", {}).get("mode") == "pr_individual_cases":
        raise ValueError("Individual grading targets are frozen; use cases freeze with verified reference evidence")
    if summary.get("valid") is not True:
        raise ValueError("Cannot promote an invalid validation report")
    cats = normalize_transition_names(summary["categories"])
    counts = normalize_transition_names(summary["counts"])
    # Keep the familiar top-level names; nested fields distinguish the evidence.
    # Every failed-to-pass and not-run-to-pass case counts, with no eligibility filter.
    entry = {k: v for k, v in row.items() if k not in _DROP_FIELDS}
    # Curate well-formed patches into the benchmark: `git apply` rejects a patch
    # that doesn't end in a newline as "corrupt". The resolved patches normally
    # arrive newline-terminated (loader.prepare_workdir already normalizes what it
    # writes), but guarantee it here so the frozen NIST manifest is valid
    # regardless of how fix/test_patch were produced.
    entry["patch"] = fix_patch if fix_patch.endswith("\n") else fix_patch + "\n"
    entry["test_patch"] = test_patch if test_patch.endswith("\n") else test_patch + "\n"
    issue_fields = load_issue_fields(entry["instance_id"])
    if issue_fields is not None:
        entry["issue"] = issue_fields
        for key in issue_fields:
            entry.pop(key, None)
    entry["FAIL_TO_PASS"] = cats["R2_FAIL_TO_R3_PASS"] + not_run_to_pass_targets(cats)
    entry["PASS_TO_PASS"] = cats["R2_PASS_TO_R3_PASS"]
    internal_categories = {"ONLY_IN_R3_COLLATERAL", "ONLY_IN_R3_FAILED", "ONLY_IN_R2",
                           "R2_SKIP_TO_R3_PASS", "R2_ERROR_TO_R3_PASS", "INCONCLUSIVE"}
    entry["pqc_bench"] = {
        # Validation diagnostics remain in reports. Approved target lists above
        # are computed before omitting these categories from published metadata.
        "counts": {k: v for k, v in counts.items()
                   if k not in internal_categories},
        "categories": {k: v for k, v in cats.items()
                       if k not in internal_categories},
        "parser": parser,
        "language": language,
        "validated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    # Publish the command, recipe fingerprint, and any verified image reference.
    # The parent image belongs to the build recipe, not the published manifest.
    if execution:
        entry["pqc_bench"]["execution"] = {
            k: v for k, v in execution.items() if k != "skip_r1"
        }
    return _upsert(manifest, entry)
