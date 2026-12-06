"""Reading the manifests and annotation files, and resolving where output goes."""

from __future__ import annotations

import glob
import json
from pathlib import Path

from pqc_bench.paths import BENCH
from pqc_bench.jsonl import iter_jsonl

from .config import (
    DATASETS,
    EXPORT_RESULTS_DIR,
    _ANNOTATION_SOURCE_RANK,
)
def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return list(iter_jsonl(path, resolve_artifacts=True))


def export_output_paths(
    root: Path,
    dataset: str,
    requested_out: str | None = None,
) -> tuple[Path, Path]:
    """Resolve workbook and CSV destinations without cross-dataset collisions."""
    default_output_name = DATASETS[dataset][1]
    if requested_out:
        requested_path = Path(requested_out)
        out_path = (
            root / requested_path
            if not requested_path.is_absolute()
            else requested_path
        )
        csv_dir = out_path.with_suffix("").parent / (out_path.stem + "_csv")
        return out_path, csv_dir

    results_dir = BENCH / EXPORT_RESULTS_DIR
    out_path = results_dir / default_output_name
    # Preserve the established flat layout for the primary direct export. Other
    # modes need distinct CSV directories because they reuse names such as
    # Instances.csv and summary.csv.
    csv_dir = (
        results_dir
        if dataset == "direct"
        else results_dir / f"{out_path.stem}_csv"
    )
    return out_path, csv_dir


def _source_dir(path: str) -> str:
    parts = Path(path).parts
    return parts[parts.index("v8") + 1] if "v8" in parts else "unknown"


def load_annotations(repo_root: Path) -> dict[tuple[str, int], dict]:
    """Map (repo, number) -> annotation entry, keeping the highest-precedence source.

    Each returned entry is annotated with `_source` (the directory it came from) so
    the export can surface it. On a tie in rank, the first file seen wins (stable).
    """
    out: dict[tuple[str, int], dict] = {}
    best_rank: dict[tuple[str, int], int] = {}
    for f in sorted(glob.glob(str(repo_root / "annotation" / "v8" / "*" / "*.annotation.pretty.json"))):
        src = _source_dir(f)
        rank = _ANNOTATION_SOURCE_RANK.get(src, 99)
        try:
            entries = json.load(open(f, encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        for e in entries:
            if "repo" not in e or "number" not in e:
                continue
            key = (e["repo"], e["number"])
            if key not in best_rank or rank < best_rank[key]:
                e = dict(e, _source=src)
                out[key] = e
                best_rank[key] = rank
    return out


# --------------------------------------------------------------- field helpers
