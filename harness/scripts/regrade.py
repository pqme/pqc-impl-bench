"""Re-grade a recorded inference run with the current grader, using the run's own configuration.

uv run python scripts/regrade.py <setting> <model> <run-id> [--instances id1,id2]

Use it after a grader fix: the run's prompts or limits may have changed since, so `pqcbench grade`
would no longer match it. Existing grades for those attempts move to out/evaluation-archive/.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time

from pqcbench.config import RunSpec, Setting
from pqcbench.dataset.loader import load_instances
from pqcbench.grading.acvp import AcvpGrader
from pqcbench.grading.pr_cases import Evaluator
from pqcbench.orchestrate.layout import Phase, RunPaths
from pqcbench.orchestrate.pipeline import RunItem, run_pipeline
from pqcbench.orchestrate.stages import DockerStages
from pqcbench.paths import default_layout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("setting")
    parser.add_argument("model")
    parser.add_argument("run_id")
    parser.add_argument("--instances", default="", help="comma-separated subset")
    args = parser.parse_args()

    layout = default_layout()
    paths = RunPaths(layout.out_root, Setting(args.setting), args.model, args.run_id)
    manifest = json.loads((paths.run_dir(Phase.INFERENCE) / "run.json").read_text())
    item = RunItem(
        spec=RunSpec.model_validate(manifest["spec"]),
        run_id=args.run_id,
        fingerprint=manifest["fingerprint"],
        template_sha256=manifest["template_sha256"],
    )
    only = [i for i in args.instances.split(",") if i] or list(item.spec.instances)
    instances = load_instances(layout.instances_dir, only=only)

    archive = layout.out_root / "evaluation-archive" / f"{args.run_id}-{int(time.time())}"
    for instance in instances:
        old = paths.run_dir(Phase.EVALUATION) / instance.instance_id
        if old.exists():
            archive.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), archive / instance.instance_id)
            print(f"archived {old} -> {archive / instance.instance_id}")

    stages = DockerStages(
        evaluator=Evaluator(root=layout.grading_root, manifest=layout.source_jsonl),
        grading_root=layout.grading_root,
        layout=layout,
        acvp=AcvpGrader(root=layout.grading_root, manifest=layout.source_jsonl),
    )
    outcomes = run_pipeline(
        instances, [item], stages, layout.out_root, infer=False, grade=True, echo=print
    )
    return 1 if any(o.status == "failed" for o in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
