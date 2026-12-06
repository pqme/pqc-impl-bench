"""Argument parsing and the run loop."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from pqc_bench.docker_runner import image_tag

from pqc_bench.paths import BENCH

from pqc_bench.recipes import get_recipe

from .config import DEFAULT_JSONL, DEFAULT_RESULTS_ROOT, PHASES, SCOPE_NOTES

from .helpers import atomic_json, run_logged, slug, utc_now

from .images import image_metadata, image_ready_for_suite, publish_image

from .preflight import default_ghcr_image, docker_image_exists, preflight

from .results import read_suite_result, write_summary

from .rows import load_implementation_rows, selected_rows

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--results-root", type=Path, default=DEFAULT_RESULTS_ROOT)
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--instance", action="append", default=[], help="Run one ID; repeat or comma-separate")
    parser.add_argument("--skip-build", action="store_true", help="Reuse existing local images")
    parser.add_argument("--check-only", action="store_true", help="Validate every config/build context, then exit")
    parser.add_argument("--resume", action="store_true", help="Keep completed per-instance result.json files")
    parser.add_argument(
        "--rerun-failures",
        action="store_true",
        help="With --resume, rerun existing results whose status is not complete",
    )
    parser.add_argument("--push", action="store_true", help="Tag and push each built image to GHCR")
    parser.add_argument("--ghcr-image", default=default_ghcr_image())
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    rows = selected_rows(load_implementation_rows(args.jsonl), args.instance)
    if not rows:
        raise SystemExit("No implementation instances selected")
    print(f"[preflight] validating {len(rows)} implementation instances", flush=True)
    plan = preflight(rows, args.jsonl, args.skip_build, args.push, args.ghcr_image.lower())

    run_dir = args.results_root.resolve() / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    atomic_json(run_dir / "plan.json", plan)
    free = shutil.disk_usage(run_dir).free
    print(f"[preflight] ready; free disk={free / (1024 ** 3):.1f} GiB; plan={run_dir / 'plan.json'}")
    if free < 20 * 1024 ** 3:
        print("[warning] less than 20 GiB free; broad builds and logs may exhaust disk", flush=True)
    if args.check_only:
        print("[check-only] all commands, patches, recipes, Docker contexts, and daemon checks passed")
        return 0

    atomic_json(
        run_dir / "run.json",
        {
            "started_at": utc_now(),
            "jsonl": str(args.jsonl.resolve()),
            "run_id": args.run_id,
            "instances": [row["instance_id"] for row in rows],
            "push": args.push,
            "ghcr_image": args.ghcr_image.lower(),
            "argv": sys.argv,
        },
    )
    plan_by_id = {item["instance_id"]: item for item in plan}
    results: list[dict[str, Any]] = []
    had_failure = False

    for index, row in enumerate(rows, 1):
        instance_id = row["instance_id"]
        instance_dir = run_dir / "instances" / slug(instance_id)
        result_path = instance_dir / "result.json"
        if args.resume and result_path.exists():
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if args.rerun_failures and result.get("status") != "complete":
                print(f"[resume] {instance_id}: rerunning prior {result.get('status')}", flush=True)
            else:
                if args.push and not (result.get("ghcr") or {}).get("ok"):
                    local_tag = result.get("local_image") or image_tag(instance_id)
                    if docker_image_exists(local_tag):
                        result["ghcr"] = publish_image(
                            local_tag,
                            plan_by_id[instance_id]["ghcr_tags"],
                            instance_dir / "ghcr.log",
                        )
                        tests_ok = (
                            (result.get("focused") or {}).get("runner_exit") == 0
                            and (result.get("broad") or {}).get("runner_exit") == 0
                        )
                        push_ok = result["ghcr"]["ok"]
                        if tests_ok and push_ok:
                            result["status"] = "complete"
                        elif tests_ok:
                            result["status"] = "push-failure"
                        elif push_ok:
                            result["status"] = "test-failure"
                        else:
                            result["status"] = "test-and-push-failure"
                        result["finished_at"] = utc_now()
                        atomic_json(result_path, result)
                results.append(result)
                write_summary(run_dir, results)
                print(f"[resume] {instance_id}: kept existing tests and checked GHCR state", flush=True)
                if result.get("status") != "complete":
                    had_failure = True
                continue

        print(f"\n[{index}/{len(rows)}] {instance_id}", flush=True)
        instance_started = utc_now()
        instance_dir.mkdir(parents=True, exist_ok=True)
        recipe = get_recipe(row["repo"], instance_id)
        focused_dir = instance_dir / "focused"
        broad_dir = instance_dir / "broad"
        base_cmd = [
            sys.executable,
            str(BENCH / "run_instance.py"),
            "--jsonl",
            str(args.jsonl.resolve()),
            "--instance-id",
            instance_id,
        ]
        focused_cmd = base_cmd + ["--workdir", str(focused_dir)]
        if args.skip_build:
            focused_cmd.append("--skip-build")
        focused_log = instance_dir / "focused.runner.log"
        focused_exit = run_logged(focused_cmd, focused_log)

        local_tag = image_tag(instance_id)
        focused_output = focused_log.read_text(encoding="utf-8")
        # A nonzero run_instance exit can simply mean benchmark validity failed;
        # report.json or the post-build [test] marker proves that this invocation
        # nevertheless built/selected the intended image. Without either marker,
        # do not accidentally reuse and publish a stale tag from an older run.
        # A reused image is publishable only after run_instance has verified its
        # embedded patches and reached testing. `--skip-build` alone is not proof:
        # a stale image exits before the [test] marker and must never be pushed.
        image_ready = image_ready_for_suite(focused_dir, focused_output)
        broad_cmd = base_cmd + [
            "--workdir",
            str(broad_dir),
            "--full-tests",
            "--skip-build",
        ]
        if image_ready and docker_image_exists(local_tag):
            broad_exit: int | None = run_logged(broad_cmd, instance_dir / "broad.runner.log")
            broad_result = read_suite_result(
                broad_dir, broad_exit, recipe.full_test_command or ""
            )
        else:
            broad_exit = None
            broad_result = {
                "runner_exit": None,
                "command": recipe.full_test_command or "",
                "workdir": str(broad_dir),
                "report": None,
                "phase_exit_codes": {phase: None for phase in PHASES},
                "skipped": "focused image build did not complete; stale local tag was not reused",
            }
            print(f"[broad] skipped: {broad_result['skipped']}", flush=True)

        result: dict[str, Any] = {
            "instance_id": instance_id,
            "repo": row["repo"],
            "number": row["number"],
            "base_commit": row["base_commit"],
            "started_at": instance_started,
            "scope_note": SCOPE_NOTES.get(instance_id, ""),
            "focused": read_suite_result(focused_dir, focused_exit, recipe.test_command),
            "broad": broad_result,
            "image": image_metadata(local_tag) if image_ready else None,
            "local_image": local_tag,
            "ghcr_tags": plan_by_id[instance_id]["ghcr_tags"],
        }
        if args.push and image_ready and result["image"] is not None:
            result["ghcr"] = publish_image(
                local_tag, plan_by_id[instance_id]["ghcr_tags"], instance_dir / "ghcr.log"
            )
        result["finished_at"] = utc_now()
        result["status"] = "complete" if focused_exit == 0 and broad_exit == 0 else "test-failure"
        if args.push and not (result.get("ghcr") or {}).get("ok"):
            result["status"] = "push-failure" if result["status"] == "complete" else "test-and-push-failure"
        result["result_file"] = str(result_path)
        atomic_json(result_path, result)
        results.append(result)
        write_summary(run_dir, results)
        if result["status"] != "complete":
            had_failure = True
        print(f"[record] {result['status']} -> {result_path}", flush=True)

    run_meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    run_meta["finished_at"] = utc_now()
    run_meta["had_failure"] = had_failure
    atomic_json(run_dir / "run.json", run_meta)
    print(f"\n[done] JSON: {run_dir / 'summary.json'}")
    print(f"[done] CSV : {run_dir / 'summary.csv'}")
    return 1 if had_failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
