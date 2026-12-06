"""Filesystem layout, resolved from configuration rather than the current directory."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = HARNESS_ROOT.parent

INSTANCES_DIRNAME = "instances"
# The frozen dataset, grading references and adapters live in pqc-bench/.
PQC_BENCH_ROOT = REPO_ROOT / "pqc-bench"


@dataclass(frozen=True)
class Layout:
    """Where the harness reads benchmark data and writes outputs."""

    data_root: Path
    out_root: Path
    specs_root: Path
    templates_root: Path
    overrides_file: Path
    spec_map_file: Path
    source_jsonl: Path  # the frozen dataset, read only by ``data import``
    grading_root: Path  # resolves pqc_bench.grading.reference / adapter paths

    @property
    def instances_dir(self) -> Path:
        """Per-instance split of the dataset written by ``data import``."""
        return self.data_root / INSTANCES_DIRNAME


def default_layout() -> Layout:
    """Repository defaults; override with PQCBENCH_DATA, _OUT, _SOURCE, _GRADING_ROOT."""
    data_root = Path(os.environ.get("PQCBENCH_DATA", REPO_ROOT / "data"))
    out_root = Path(os.environ.get("PQCBENCH_OUT", HARNESS_ROOT / "out"))
    source = Path(os.environ.get("PQCBENCH_SOURCE", PQC_BENCH_ROOT / "instances.jsonl"))
    grading_root = Path(os.environ.get("PQCBENCH_GRADING_ROOT", PQC_BENCH_ROOT))
    return Layout(
        data_root=data_root.resolve(),
        out_root=out_root.resolve(),
        specs_root=HARNESS_ROOT / "specs",
        templates_root=HARNESS_ROOT / "templates",
        overrides_file=HARNESS_ROOT / "instances" / "overrides.toml",
        spec_map_file=HARNESS_ROOT / "instances" / "spec_documents.toml",
        source_jsonl=source.resolve(),
        grading_root=grading_root.resolve(),
    )
