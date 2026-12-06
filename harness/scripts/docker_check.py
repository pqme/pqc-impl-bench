"""Docker check for one instance: build, leak probe, gold and empty patch grading, cleanup.

uv run python scripts/docker_check.py cloudflare__circl-470 [--keep]
"""

from __future__ import annotations

import json
import sys
import time

from pqcbench.dataset.loader import load_instances
from pqcbench.grading.pr_cases import Evaluator, ensure_image, read_evaluation, reference_image_id
from pqcbench.grading.verdict import classify
from pqcbench.images.task_image import (
    INSTANCE_LABEL,
    build_task_image,
    cleanup_instance,
    docker,
    probe_task_image,
)
from pqcbench.orchestrate.stages import runner_timings
from pqcbench.paths import default_layout


def main() -> int:
    iid, keep = sys.argv[1], "--keep" in sys.argv
    layout = default_layout()
    [instance] = load_instances(layout.instances_dir, only=[iid])
    out = layout.out_root / "docker-check" / f"{iid}-{int(time.time())}"
    out.mkdir(parents=True)
    expected = reference_image_id(layout.grading_root, instance.grading.reference)
    results: dict[str, object] = {}
    ok = True
    try:
        t = time.monotonic()
        source = ensure_image(instance.execution.base_image, expected)
        results["pull_s"] = round(time.monotonic() - t, 1)
        t = time.monotonic()
        task = build_task_image(instance, source, expected)
        results["build_s"] = round(time.monotonic() - t, 1)
        results["task_image"] = task.ref
        probe = probe_task_image(instance, task.ref)
        results["probe"] = {k: [v, d] for k, (v, d) in probe.checks.items()}
        ok &= probe.ok
        print("probe", "ok" if probe.ok else probe.failures(), flush=True)
        evaluator = Evaluator(root=layout.grading_root, manifest=layout.source_jsonl)
        for name, patch in (
            ("gold", instance.patch_path.read_text()),
            (
                "empty_tests_only",
                "diff --git a/zz_pqcbench_probe.txt b/zz_pqcbench_probe.txt\n"
                "new file mode 100644\nindex 0000000..d00491f\n--- /dev/null\n"
                "+++ b/zz_pqcbench_probe.txt\n@@ -0,0 +1 @@\n+1\n",
            ),
        ):
            t = time.monotonic()
            target = out / name
            evaluator.evaluate(
                {iid: patch}, target, log=out / f"{name}.log", scrubbed_image=task.image_id
            )
            report = read_evaluation(target, iid)
            outcome = classify(report, patch_text=patch)
            results[name] = {
                "verdict": outcome.verdict.value,
                "f2p": [outcome.f2p.passed, outcome.f2p.total],
                "seconds": round(time.monotonic() - t, 1),
                "timings": runner_timings(target),
            }
            print(name, results[name], flush=True)
        ok &= results["gold"]["verdict"] == "RESOLVED"  # type: ignore[index]
        ok &= results["empty_tests_only"]["verdict"] != "RESOLVED"  # type: ignore[index]
    finally:
        if not keep:
            cleanup_instance(iid, [] if instance.execution.base_image.startswith("sha256:") else [expected])
            left = docker("ps", "-aq", "--filter", f"label={INSTANCE_LABEL}={iid}").split()
            left += docker("images", "-q", "--filter", f"label={INSTANCE_LABEL}={iid}").split()
            repo = instance.execution.base_image.split("@")[0].rsplit(":", 1)[0]
            left += docker("images", "-q", "--filter", f"reference={repo}").split()
            results["left_behind"] = left
            ok &= not left
            print("left behind:", left)
        (out / "check.json").write_text(json.dumps(results, indent=2, default=str))
    print("PASS" if ok else "FAIL", out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
