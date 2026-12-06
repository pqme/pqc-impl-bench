"""Persist conformance reports: one file per run, one row per instance.

Two artefacts, with different jobs:

  results/acvp/<instance>/<algorithm>/<run>.json  one run, in full
  results/acvp/conformance.jsonl                 one row per (instance, set, run)

The per-run file always gets written, mirroring `run_instance.py`'s
`report.json`: a run should leave a trace without needing a flag, and it keeps
the failing-case detail that is too bulky for the aggregate.

The aggregate is an **upsert**, not an append. Rows are keyed by
(instance_id, algorithm, run_id) and kept sorted, matching how the benchmark
manifest is maintained — so re-running the *same* thing updates its row instead
of leaving two contradictory ones, while a base run, a gold run, and each
model's patch keep their own rows and files.

`run_id` is what makes the third of those work. Without it every run of an
instance wrote to one path, so grading several models kept only the last.
"""

from __future__ import annotations

import json
from pathlib import Path

from pqc_bench.acvp.outcomes import ConformanceReport

from pqc_bench.paths import ACVP_RESULTS_DIR as DEFAULT_RESULTS_DIR
AGGREGATE_NAME = "conformance.jsonl"


def report_path(report: ConformanceReport, results_dir: Path = DEFAULT_RESULTS_DIR) -> Path:
    return results_dir / report.instance_id / report.algorithm / f"{report.run_id}.json"


def write_run_report(
    report: ConformanceReport, results_dir: Path = DEFAULT_RESULTS_DIR
) -> Path:
    """Write the full report for one run, overwriting the previous one."""
    path = report_path(report, results_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def _row_key(row: dict) -> tuple[str, str, str]:
    return row.get("instance_id", ""), row.get("algorithm", ""), row.get("run_id", "")


def read_aggregate(path: Path) -> dict[tuple[str, str, str], dict]:
    """Load an aggregate JSONL into {(instance_id, algorithm, run_id): row}."""
    if not path.exists():
        return {}
    rows: dict[tuple[str, str, str], dict] = {}
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{number}: invalid JSON: {exc}") from exc
            rows[_row_key(row)] = row
    return rows


def upsert_aggregate(
    report: ConformanceReport, path: Path, results_dir: Path = DEFAULT_RESULTS_DIR
) -> Path:
    """Insert or replace this report's row, then rewrite the file sorted.

    The full case list stays in the per-run report; the aggregate keeps
    a compact row so a manifest-wide summary stays readable.
    """
    rows = read_aggregate(path)
    row = report.to_dict()
    row.pop("failures", None)
    row.pop("cases", None)
    # Relative to results_dir, so the aggregate is portable between machines
    # and checkouts. An absolute path here would break the moment the file is
    # copied or the repo is cloned elsewhere.
    row["report"] = report_path(report, results_dir).relative_to(results_dir).as_posix()
    rows[_row_key(row)] = row

    path.parent.mkdir(parents=True, exist_ok=True)
    # Write via a temporary file so an interrupted run cannot truncate the
    # aggregate, matching how the rest of the harness updates its manifests.
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for key in sorted(rows):
            handle.write(json.dumps(rows[key]) + "\n")
    tmp.replace(path)
    return path
