#!/usr/bin/env python3
"""Check that test_patch + gold patch exactly reproduce the original PR tree."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pqc_bench.loader import load_pr_row
from pqc_bench.manifest import MANIFEST
from pqc_bench.patch_verification import (
    PatchVerificationError,
    verify_patch_reconstruction,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--instance-id",
        help="Instance to verify; optional only when the JSONL contains one row.",
    )
    parser.add_argument(
        "--jsonl",
        type=Path,
        default=MANIFEST,
        help=f"Dataset JSONL (default: {MANIFEST.name}).",
    )
    parser.add_argument(
        "--repo-dir",
        type=Path,
        help="Use an existing local clone as the source instead of cloning the URL.",
    )
    parser.add_argument(
        "--target-commit",
        help="Override the PR target commit recorded in the row.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable result.",
    )
    args = parser.parse_args()

    try:
        row = load_pr_row(args.jsonl, args.instance_id)
        result = verify_patch_reconstruction(
            row,
            repository=args.repo_dir,
            target_commit=args.target_commit,
        )
    except SystemExit as exc:
        # load_pr_row reports selection/configuration failures with a textual
        # SystemExit. Python would otherwise turn that into exit 1, which this
        # command reserves for a genuine reconstructed-tree mismatch.
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            return 2
        raise
    except (OSError, PatchVerificationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    payload = {
        "instance_id": result.instance_id,
        "matches": result.matches,
        "base_commit": result.base_commit,
        "target_commit": result.target_commit,
        "target_field": result.target_field,
        "reconstructed_tree": result.reconstructed_tree,
        "expected_tree": result.expected_tree,
        "differences": result.differences,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    elif result.matches:
        print(f"PASS: {result.instance_id}")
        print("test_patch + gold patch exactly reproduce the original PR tree.")
        print(f"base:   {result.base_commit}")
        print(f"target: {result.target_commit} ({result.target_field})")
        print(f"tree:   {result.expected_tree}")
    else:
        print(f"FAIL: {result.instance_id}")
        print("The reconstructed tree differs from the original PR tree.")
        print(f"reconstructed: {result.reconstructed_tree}")
        print(f"expected:      {result.expected_tree}")
        if result.differences:
            print("\nDiffering files:")
            print(result.differences)
    return 0 if result.matches else 1


if __name__ == "__main__":
    sys.exit(main())
