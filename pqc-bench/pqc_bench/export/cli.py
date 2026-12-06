"""The export command."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pqc_bench.paths import BENCH, ROOT

from .config import (
    DATASETS,
    DATASET_RELATIONS,
)

from .fields import build_language_map, select_dataset_instances
from .rows import candidate_pool_rows, instance_rows, instance_sheets, not_integrable_rows
from .sources import export_output_paths, load_annotations, read_jsonl
from .summary import summary_sheets
from .writers import write_csvs, write_xlsx
from .patch_stats import methodology_rows, patch_rows, patch_summary
def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--repo-root", default=str(ROOT),
        help=(
            "Repository root for annotation/ and filters/ lookups, and relative "
            "--out paths (default: this checkout). Manifests and default outputs "
            "are always found relative to this installation."
        ),
    )
    ap.add_argument(
        "--dataset", choices=DATASETS, default="direct",
        help="Instance subset to export (default: direct)",
    )
    ap.add_argument(
        "--out", default=None,
        help=(
            "Output .xlsx path (default is dataset-specific under "
            "pqc-bench/benchmark_export_results/)"
        ),
    )
    ap.add_argument("--manifest", type=Path, help="Override dataset input, including a compact manifest")
    github_options = ap.add_mutually_exclusive_group()
    github_options.add_argument("--github-stats", action="store_true",
                    help="Fetch original PR/commit totals through gh (requires GitHub access)")
    github_options.add_argument("--github-stats-file", type=Path,
                                help="Reuse a previously saved GitHub statistics JSON snapshot")
    args = ap.parse_args()

    root = Path(args.repo_root).resolve()
    input_name, _ = DATASETS[args.dataset]
    instances_path = args.manifest or BENCH / input_name
    if not instances_path.is_file():
        ap.error(f"dataset not found: {instances_path}")

    instances = select_dataset_instances(read_jsonl(instances_path), args.dataset)
    nis = read_jsonl(BENCH / "not_integrable.jsonl")
    annotations = load_annotations(root)
    lang_map = build_language_map(root)

    integrated_keys = {(r.get("repo"), r.get("number")) for r in instances}
    inst_rows = instance_rows(instances, annotations, lang_map)
    ni_rows = not_integrable_rows(nis, annotations, lang_map)
    pool_rows = candidate_pool_rows(annotations, integrated_keys)
    summaries = summary_sheets(inst_rows, ni_rows, annotations, args.dataset)

    sheets = instance_sheets(inst_rows, args.dataset)
    visible_ids = {r["instance_id"] for rows in sheets.values() for r in rows}
    visible_rows = [r for r in inst_rows if r["instance_id"] in visible_ids]
    cache = json.loads(args.github_stats_file.read_text()) if args.github_stats_file else None
    stats = patch_rows(instances, visible_rows, github=args.github_stats, github_cache=cache)
    sheets["Patch Statistics"] = stats
    sheets["Methodology"] = methodology_rows()
    for blocks in summaries.values():
        blocks.extend(patch_summary(stats))
    # Temporarily hidden:
    # sheets["Not Integrable"] = ni_rows
    # sheets["Candidate Pool"] = pool_rows

    out_path, csv_dir = export_output_paths(root, args.dataset, args.out)
    write_csvs(csv_dir, sheets, summaries)
    if args.github_stats or args.github_stats_file:
        snapshot = {r["instance_id"]: {
            **{k: r[f"whole_pr_{k}"] for k in ("changed_files", "additions", "deletions")},
            "source": r["whole_pr_source"], "url": r["pr_link"],
            "retrieved_at": r["whole_pr_retrieved_at_utc"],
        } for r in stats}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.with_suffix(".github-stats.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    if write_xlsx(out_path, sheets, summaries):
        print(f"[xlsx] wrote {out_path}")
    else:
        print("[xlsx] openpyxl not available - CSV mirror only")
    print(f"[csv ] wrote {csv_dir}/ ({', '.join(f'{k}={len(v)}' for k, v in sheets.items())})")
    relation_filter = DATASET_RELATIONS.get(args.dataset)
    filter_note = f" relation={relation_filter}" if relation_filter else ""
    print(f"[data] dataset={args.dataset}{filter_note} source={instances_path} output={out_path}")
    print(f"[stats] instances={len(inst_rows)} not_integrable={len(ni_rows)} annotations={len(annotations)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
