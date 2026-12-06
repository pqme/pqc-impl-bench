#!/usr/bin/env python3
"""pqc-bench: evaluate one dataset instance end to end.

Picks a PR row by `--instance-id` from the curated dataset, builds a Docker
image at the PR's base commit using that repo's recipe, then runs the test
suite three times (base / +test_patch / +test_patch+fix_patch) and categorises
R2 vs R3 into explicit phase-transition categories.

Adding a new instance:
  1. ensure the row is in the dataset JSONL (it carries patch/test_patch/base_commit),
  2. if its repo is new, add a Recipe in pqc_bench/recipes.py.
Then: python run_instance.py --instance-id <id>
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from pqc_bench.paths import BENCH, DOCKERFILE_TEMPLATE, ROOT
from pqc_bench.docker_runner import (
    build_image,
    image_tag,
    run_phase,
    verify_image_patches,
)
from pqc_bench.loader import load_pr_row, prepare_workdir
from pqc_bench.manifest import promote
from pqc_bench.parse import get_parser, botan_silent_groups
from pqc_bench.recipes import get_recipe, recipe_digest
from pqc_bench.report import (
    categorize,
    not_run_to_pass_targets,
    validate,
    validate_broad,
    write_report,
)

DEFAULT_JSONL = BENCH / "instances.jsonl"

APPLY_TEST = "git apply --whitespace=nowarn --ignore-whitespace /tmp/test.patch"
APPLY_BOTH = (
    "git apply --whitespace=nowarn --ignore-whitespace /tmp/test.patch && "
    "git apply --whitespace=nowarn --ignore-whitespace /tmp/fix.patch"
)


def resolve_jsonl(explicit: Path | None) -> Path:
    path = explicit or DEFAULT_JSONL
    if not path.exists():
        raise SystemExit(f"Dataset JSONL not found: {path}. Pass --jsonl.")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", default=None,
                        help="Instance to evaluate (e.g. cloudflare__circl-470). "
                             "Optional only if --jsonl has a single row.")
    parser.add_argument("--jsonl", type=Path, default=None,
                        help="Dataset JSONL (default: workshop instances.jsonl).")
    parser.add_argument("--workdir", type=Path, default=None,
                        help="Workdir for build context, patches, and logs. "
                             "Default: /tmp/pqc-bench/<instance_id>.")
    parser.add_argument("--skip-build", action="store_true",
                        help="Skip docker build (image must already exist).")
    parser.add_argument("--skip-r1", action="store_true",
                        help="Skip the base (no-patch) run; only do R2 and R3. "
                             "Disables the anomaly validity check.")
    parser.add_argument("--freeze", action="store_true",
                        help="If the run is valid, promote it into the NIST-standard "
                             "implementation benchmark: the full source row + "
                             "resolved patches + verified FAIL_TO_PASS / "
                             "PASS_TO_PASS.")
    parser.add_argument("--grouped-tests", action="store_true",
                        help="Run the historical grouped parser as a diagnostic instead of individual grading")
    parser.add_argument("--full-tests", action="store_true",
                        help="Use recipe.full_test_command instead of the focused "
                             "benchmark test_command. Writes to a '-full' workdir "
                             "by default and cannot be combined with --freeze.")
    args = parser.parse_args()
    if args.full_tests and args.freeze:
        raise SystemExit("--full-tests is for diagnostics; do not combine it with --freeze")

    jsonl = resolve_jsonl(args.jsonl)
    print(f"[load] reading {jsonl}")
    row = load_pr_row(jsonl, args.instance_id)
    instance_id = row.get("instance_id") or args.instance_id or "single"
    individual = row.get("pqc_bench", {}).get("grading", {}).get("mode") == "pr_individual_cases"
    if individual and args.freeze:
        raise SystemExit("Individual targets are already frozen; use cases freeze to replay verified references")
    recipe = get_recipe(row["repo"], instance_id)
    print(
        f"[load] {instance_id}  {row['repo']}#{row['number']} "
        f"@ {row['base_commit'][:12]}  "
        f"(patch={len(row['patch'])}B, test_patch={len(row['test_patch'])}B, "
        f"parser={recipe.parser})"
    )

    if args.full_tests and recipe.full_test_command is None:
        raise SystemExit(
            f"{row['repo']} has no full_test_command configured in its recipe"
        )
    workdir_name = f"{instance_id}-full" if args.full_tests else instance_id
    workdir: Path = args.workdir or Path("/tmp/pqc-bench") / workdir_name
    if workdir.exists():
        shutil.rmtree(workdir)
    prepare_workdir(row, recipe, workdir, DOCKERFILE_TEMPLATE)
    print(f"[prep] wrote Dockerfile + patches to {workdir}")

    tag = image_tag(instance_id)
    if not args.skip_build:
        build_image(workdir, tag)
    else:
        print(f"[build] skipped (using existing image {tag})")
        try:
            verify_image_patches(workdir, tag)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
        print("[build] verified embedded patches match staged frozen patches")

    if individual and not (args.full_tests or args.grouped_tests):
        from pqc_bench.individual_adapters.grading import checked_path
        from pqc_bench.individual_adapters.run import run

        bundle = checked_path(BENCH, row["pqc_bench"]["grading"]["adapter"])
        output = workdir / "individual"
        run(row, bundle, output, tag, phases=("R2", "R3") if args.skip_r1 else ("R1", "R2", "R3"))
        report = json.loads((output / "evaluation.json").read_text())
        (workdir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(f"[report] individual grading: {workdir / 'report.json'}")
        return 0 if report["resolved"] else 1

    test_cmd = recipe.full_test_command if args.full_tests else recipe.test_command
    print(f"[test] {'full suite' if args.full_tests else 'focused'} command: {test_cmd}")
    parse = get_parser(recipe.parser)

    r1 = None
    if not args.skip_r1:
        _, r1_log = run_phase(tag, "r1_base", "", test_cmd, workdir)
        r1 = parse(r1_log)
    _, r2_log = run_phase(tag, "r2_test_patch", APPLY_TEST, test_cmd, workdir)
    _, r3_log = run_phase(tag, "r3_test_and_fix", APPLY_BOTH, test_cmd, workdir)

    r2 = parse(r2_log)
    r3 = parse(r3_log)
    print(
        f"[parse] R1: {'-' if r1 is None else len(r1)} | "
        f"R2: {len(r2)} tests | R3: {len(r3)} tests"
    )

    cats = categorize(r2, r3, r1)
    validator = validate_broad if args.full_tests else validate
    valid, error_msg, remark = validator(r1, r2, r3, cats)

    # A botan group can be registered yet run nothing (a missing --enable-modules
    # dependency), in which case it prints a bare header and the phase still exits
    # 0. The remaining groups then pass and the instance looks valid while quietly
    # covering less than the recipe asked for, so treat a requested-but-silent
    # group in the fix phase as a recipe defect rather than a passing run.
    if valid and recipe.parser == "botan":
        silent = botan_silent_groups(test_cmd, r3)
        if silent:
            valid = False
            error_msg = (
                f"test_command requested botan group(s) that reported no test: "
                f"{', '.join(silent)} — registered but nothing ran "
                f"(usually a module the group needs is not enabled)"
            )
    summary = write_report(row, r1, r2, r3, cats, valid, error_msg, workdir, remark)
    print(f"[report] wrote {workdir / 'report.json'}")
    print(json.dumps(summary["counts"], indent=2))
    print(f"[valid] {valid}" + (f"  — {error_msg}" if not valid else ""))
    if remark:
        print(f"[remark] {remark}")

    if args.freeze:
        if valid:
            fix_patch = (workdir / "fix.patch").read_text(encoding="utf-8")
            test_patch = (workdir / "test.patch").read_text(encoding="utf-8")
            execution = {
                "test_command": test_cmd,
                "recipe_digest": recipe_digest(recipe),
                "skip_r1": bool(args.skip_r1),
            }
            manifest = promote(
                row, summary, fix_patch, test_patch, recipe.parser, recipe.language,
                execution=execution,
            )
            n_targets = len(cats["R2_FAIL_TO_R3_PASS"]) + len(not_run_to_pass_targets(cats))
            print(
                f"[promote] wrote {instance_id} into benchmark {manifest} "
                f"(FAIL_TO_PASS={n_targets}"
                + f", PASS_TO_PASS={len(cats['R2_PASS_TO_R3_PASS'])})"
            )
        else:
            print("[promote] skipped — run is not valid")

    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
