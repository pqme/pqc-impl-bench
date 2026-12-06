"""Export the pqc-bench benchmark to an Excel workbook (+ CSV mirror).

By default, reads the NIST-standardized implementation benchmark
(`instances.direct_pqc.implementations.nist_standard.jsonl`). Use
`--dataset direct-implementations` or `--dataset direct-fixes` to export all
algorithm-implementation or algorithm-fix instances separately, `--dataset
surrounding` for the separate surrounding-crypto export, or `--dataset all` for
the combined frozen benchmark. Annotation data comes from `annotation/v8/`.

The workbook holds:

  1. Summary    aggregate tables — counts by language/repo/parser, F2P/P2P stats,
                annotation distributions, not-integrable reasons. For now the
                combined direct export shows only Implementations Summary and
                Implementations; the other direct tabs stay commented in `cli`
                for easy restoration.
  2. Instances  one row per integrated instance: PR link, language, run results
                (phase-transition counts, parser, flip type) and the
                matched annotation labels.

The Not Integrable and Candidate Pool sheets are temporarily disabled in `cli`
but can be restored without changing their row-building logic.

Usage, from the pqc-bench directory:

    python3 -m pqc_bench.export
    python3 -m pqc_bench.export --dataset direct-implementations
    python3 -m pqc_bench.export --dataset direct-fixes
    python3 -m pqc_bench.export --dataset surrounding
    python3 -m pqc_bench.export --dataset all --github-stats

The repository root defaults to this checkout regardless of the working
directory. `--repo-root` overrides annotation and single-language kept-list
lookups, and the base for relative `--out` paths. Manifests and default outputs
remain relative to this installation.

For the 14-instance workshop manifest, use --dataset all. Install Excel support
with `pip install -e '.[export]'`. --github-stats reads original PR/commit totals
through the GitHub CLI (`gh`); it requires GitHub access and fails on API errors.
A successful GitHub export saves a sibling .github-stats.json snapshot. Reuse it
without network access via --github-stats-file PATH; original retrieval timestamps
are retained. Without either option, whole-change counts use existing manifest
metadata or remain blank.
Gold/test counts are always calculated from their patch payloads using Git.
Compact-manifest artifacts are resolved and verified before calculating counts.

The Patch Statistics tab contains separate whole-PR/commit, gold and test file,
addition and deletion counts, binary counts, shared-file counts, patch hashes,
and GitHub retrieval timestamps. The Summary includes totals and medians for
each scope. Methodology documents counting rules and exclusions. Separate ACVP
and reporting patches are excluded. GitHub and local binary classifications can
differ (for OpenSSL #26715, GitHub counts four lines in two binary .dat fixtures).

Falls back to CSV-only if openpyxl is unavailable; always writes the CSV mirror.

  config     dataset names, column lists, annotation precedence
  sources    reading the manifests and annotations, resolving output paths
  fields     deriving one column value from a row
  rows       turning dataset rows into the workbook's sheets
  summary    the counts and distributions that head the workbook
  writers    writing the CSV mirror and the Excel workbook
  cli        the export command
"""

from __future__ import annotations

from .cli import main
from .config import DATASETS, DATASET_RELATIONS, INSTANCE_COLUMNS, TEMPORARILY_DISABLED_INSTANCE_IDS
from .fields import annotation_values, flip_type, language_of, select_dataset_instances
from .rows import (
    candidate_pool_rows,
    instance_rows,
    instance_sheets,
    not_integrable_rows,
    project_columns,
)
from .sources import export_output_paths, load_annotations, read_jsonl
from .summary import summary_blocks, summary_sheets
from .writers import write_csvs, write_xlsx

# Re-exported so callers have one import site for a row's labels.
from pqc_bench.taxonomy import nist_revision_status, pqc_family, pqc_relation, test_scope

__all__ = [
    "DATASETS",
    "DATASET_RELATIONS",
    "INSTANCE_COLUMNS",
    "TEMPORARILY_DISABLED_INSTANCE_IDS",
    "annotation_values",
    "candidate_pool_rows",
    "export_output_paths",
    "flip_type",
    "instance_rows",
    "instance_sheets",
    "language_of",
    "load_annotations",
    "main",
    "nist_revision_status",
    "not_integrable_rows",
    "pqc_family",
    "pqc_relation",
    "project_columns",
    "read_jsonl",
    "select_dataset_instances",
    "summary_blocks",
    "summary_sheets",
    "test_scope",
    "write_csvs",
    "write_xlsx",
]
