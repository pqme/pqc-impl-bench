"""Evaluate model patches against frozen individual PR-case grading targets."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess

from pqc_bench.individual_cases import text_hash, write_new
from pqc_bench.individual_adapters.grading import checked_path, load_reference, score
from pqc_bench.individual_adapters.run import run
from pqc_bench.loader import load_pr_row
from pqc_bench.paths import BENCH


def evaluate_patch(row: dict, patch: Path, output: Path, *, image: str | None = None,
                   timeout: float = 3600, fetch_dependencies: bool = False,
                   scrubbed_image: str | None = None) -> dict:
    reference, _ = load_reference(row)
    bundle = checked_path(BENCH, row["pqc_bench"]["grading"]["adapter"])
    if scrubbed_image and image:
        raise ValueError("use either --image or --scrubbed-image")
    scrubbed = dict(base_image_id=reference["image_id"], inject_test_patch=True) if scrubbed_image else {}
    run(row, bundle, output, scrubbed_image or image or reference["image_id"], phases=("R3",),
        timeout=timeout, candidate=patch, fetch_dependencies=fetch_dependencies, **scrubbed)
    # The runner also writes this report for `cases run --candidate-patch`.
    return json.loads((output / "evaluation.json").read_text())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=BENCH / "instances.jsonl")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--candidate-patch", type=Path)
    source.add_argument("--predictions", type=Path, help="Inference predictions JSONL (instance_id, model_patch)")
    source.add_argument("--run-dir", type=Path, help="Score an existing R3 run without Docker")
    parser.add_argument("--instance-id")
    parser.add_argument("--output", type=Path, required=True, help="New directory for evidence and scores")
    image = parser.add_mutually_exclusive_group()
    image.add_argument("--image", help="Existing local base image (must match frozen reference)")
    image.add_argument("--scrubbed-image", metavar="IMAGE",
                       help="Derived image without /tmp/test.patch, /tmp/fix.patch or future history, "
                            "labelled pqcbench.base-image-id=<reference image_id>; the hidden test "
                            "patch is copied into the grading container only")
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--fetch-dependencies", action="store_true",
                        help="Not allowed for candidate patches, which always run without network")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    if not args.predictions and not args.instance_id:
        parser.error("--instance-id is required for a patch or an existing run")
    if args.fetch_dependencies and not args.run_dir:
        parser.error("candidate patches always run with --network none; --fetch-dependencies is not allowed")
    if args.run_dir and (args.image or args.scrubbed_image):
        parser.error("--run-dir scores existing evidence and takes no image")
    if args.predictions:
        predictions = [json.loads(line) for line in args.predictions.read_text().splitlines() if line.strip()]
        if args.instance_id:
            predictions = [p for p in predictions if p["instance_id"] == args.instance_id]
    else:
        predictions = [{"instance_id": args.instance_id, "model_patch": args.candidate_patch.read_text() if args.candidate_patch else None}]
    ids = [p["instance_id"] for p in predictions]
    if not ids or len(ids) != len(set(ids)):
        parser.error("require nonempty predictions with unique instance IDs")
    if args.predictions and any(not isinstance(p.get("model_patch"), str) for p in predictions):
        parser.error("each prediction must contain model_patch text (an empty patch is allowed)")
    # Validate all references before launching any containers.
    rows = {iid: load_pr_row(args.manifest, iid) for iid in ids}
    for row in rows.values():
        load_reference(row)
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for prediction in predictions:
        iid = prediction["instance_id"]
        row = rows[iid]
        directory = args.output / iid
        try:
            if args.run_dir:
                report = score(row, args.run_dir)
                write_new(directory / "evaluation.json", report)
            else:
                patch = args.output / (iid + ".patch")
                patch.write_text(prediction["model_patch"])
                report = evaluate_patch(row, patch, directory, image=args.image, timeout=args.timeout,
                                        scrubbed_image=args.scrubbed_image)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            report = {"instance_id": iid, "status": "EVALUATION_ERROR", "resolved": False,
                      "error": str(exc), "reference_sha256": row["pqc_bench"]["grading"]["reference_sha256"],
                      "implementation_patch_sha256": text_hash(prediction["model_patch"]) if prediction["model_patch"] is not None else None}
            write_new(directory / "evaluation.json", report)
        results.append({k: v for k, v in report.items() if k not in {"cases", "groups", "operations"}})
        print(iid, report["status"], "resolved=" + str(report["resolved"]), flush=True)
    resolved = sum(r["resolved"] for r in results)
    write_new(args.output / "summary.json", {"instances": len(results), "resolved": resolved,
              "resolution_rate": resolved / len(results), "results": results})
    return int(any(r["status"] != "VALID" for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
