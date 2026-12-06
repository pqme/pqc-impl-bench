#!/usr/bin/env python3
"""Build the NIST-standard implementation manifest gradually, one PR at a time.

The benchmark is assembled by hand-finishing one instance at a time. This script
is the bookends around that work:

  1. extract — copy a single candidate row out of the pool
               (filters/v8/annotation_kept_prs.jsonl) into its own temp JSONL.
  2. ...you do the setup: add recipes/<org>/<name>.toml if needed, then run the
     harness against the temp file until it's valid, e.g.:
         python3 run_instance.py --instance-id <id> \\
                 --jsonl /tmp/pqc-bench-rows/<id>.jsonl
  3. append  — once that run is valid, promote the instance into the active NIST
               manifest (source row + resolved patches + verified results).

`append` reads the last run's report.json + resolved patches from the workdir;
it does NOT re-run the suite, and it refuses to append an invalid run.

Usage:
  python3 stage_instance.py extract <instance_id> [--source PATH]
  python3 stage_instance.py append  <instance_id> [--workdir PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pqc_bench.artifacts import REFERENCE, resolve_row
from pqc_bench.paths import ROOT
from pqc_bench.manifest import MANIFEST, promote
from pqc_bench.recipes import get_recipe, recipe_digest
from pqc_bench.report import normalize_transition_names

DEFAULT_SOURCE = ROOT / "filters/v8/annotation_kept_prs.jsonl"
# Temp rows live outside any run workdir (run_instance wipes its workdir on start).
ROWS_DIR = Path("/tmp/pqc-bench-rows")


def _row_path(instance_id: str) -> Path:
    return ROWS_DIR / f"{instance_id}.jsonl"


def _default_workdir(instance_id: str) -> Path:
    return Path("/tmp/pqc-bench") / instance_id


def cmd_extract(args: argparse.Namespace) -> int:
    if not args.source.exists():
        raise SystemExit(f"source not found: {args.source}")
    match: str | None = None
    with args.source.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("instance_id") == args.instance_id:
                if REFERENCE in row:
                    match = json.dumps(resolve_row(row, args.source), ensure_ascii=False) + "\n"
                else:
                    match = line if line.endswith("\n") else line + "\n"
                break
    if match is None:
        raise SystemExit(f"instance_id {args.instance_id!r} not found in {args.source}")

    ROWS_DIR.mkdir(parents=True, exist_ok=True)
    out = _row_path(args.instance_id)
    out.write_text(match, encoding="utf-8")
    print(f"[extract] wrote single-row file → {out}")
    print("[extract] next: ensure a recipe exists, then run the setup:")
    print(f"    python3 run_instance.py --instance-id {args.instance_id} --jsonl {out}")
    print(f"    # then, once valid:  python3 stage_instance.py append {args.instance_id}")
    return 0


def cmd_append(args: argparse.Namespace) -> int:
    row_path = _row_path(args.instance_id)
    if not row_path.exists():
        raise SystemExit(
            f"no staged row at {row_path} — run "
            f"`stage_instance.py extract {args.instance_id}` first"
        )
    row = json.loads(row_path.read_text(encoding="utf-8").strip())

    workdir = args.workdir or _default_workdir(args.instance_id)
    report = workdir / "report.json"
    if not report.exists():
        raise SystemExit(
            f"no report at {report} — run the setup first:\n"
            f"    python3 run_instance.py --instance-id {args.instance_id} --jsonl {row_path}"
        )
    summary = json.loads(report.read_text(encoding="utf-8"))
    if summary.get("instance_id") != args.instance_id:
        raise SystemExit(
            f"report.json is for {summary.get('instance_id')!r}, not {args.instance_id!r} "
            f"— check --workdir"
        )
    # Guard against a stale workdir: a leftover valid run for the same id but an
    # older base_commit (or different repo/number) would otherwise promote stale
    # patches/results. The report and the staged row must agree on identity.
    mismatch = [
        f for f in ("repo", "number", "base_commit")
        if str(summary.get(f)) != str(row.get(f))
    ]
    if mismatch:
        details = ", ".join(
            f"{f}: report={summary.get(f)!r} != staged={row.get(f)!r}" for f in mismatch
        )
        raise SystemExit(
            f"workdir report.json does not match the staged row on {mismatch} "
            f"({details}) — the workdir holds a stale run; re-run the setup for "
            f"{args.instance_id} before appending"
        )
    if not summary.get("valid"):
        raise SystemExit(
            f"last run is not valid ({summary.get('error_msg')}) — fix the setup and "
            "re-run before appending"
        )

    fix_patch = (workdir / "fix.patch").read_text(encoding="utf-8")
    test_patch = (workdir / "test.patch").read_text(encoding="utf-8")
    recipe = get_recipe(row["repo"], args.instance_id)
    execution = {
        "test_command": recipe.test_command,
        "recipe_digest": recipe_digest(recipe),
        "skip_r1": summary.get("r1_count") is None,
    }
    promote(
        row, summary, fix_patch, test_patch, recipe.parser, recipe.language,
        execution=execution,
    )

    c = normalize_transition_names(summary["counts"])
    print(
        f"[append] promoted {args.instance_id} into {MANIFEST} "
        f"(R2_FAIL_TO_R3_PASS={c['R2_FAIL_TO_R3_PASS']}, R2_PASS_TO_R3_PASS={c['R2_PASS_TO_R3_PASS']})"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True)

    pe = sub.add_parser("extract", help="copy a candidate row into its own temp JSONL")
    pe.add_argument("instance_id")
    pe.add_argument("--source", type=Path, default=DEFAULT_SOURCE,
                    help=f"candidate pool JSONL (default: {DEFAULT_SOURCE})")
    pe.set_defaults(func=cmd_extract)

    pa = sub.add_parser(
        "append",
        help="promote a validated instance into the NIST implementation manifest",
    )
    pa.add_argument("instance_id")
    pa.add_argument("--workdir", type=Path, default=None,
                    help="run workdir holding report.json + patches "
                         "(default: /tmp/pqc-bench/<instance_id>)")
    pa.set_defaults(func=cmd_append)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
