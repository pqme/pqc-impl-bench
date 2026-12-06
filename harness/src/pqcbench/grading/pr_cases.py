"""PR-case grading through the pqc-bench evaluator (``pqc-bench/pqc_bench/evaluate.py``).

Runs it as a subprocess from ``pqc-bench/`` and reads one ``evaluation.json`` per instance.
The evaluator refuses to overwrite an output directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pqcbench.grading.verdict import GradeOutcome, classify
from pqcbench.io_atomic import write_text

EVALUATION_FILE = "evaluation.json"


class EvaluatorError(RuntimeError):
    """The evaluator could not be started or produced no readable output."""


@dataclass(frozen=True)
class Evaluator:
    """Where the pqc-bench code and manifest live and how to run it."""

    root: Path  # the pqc-bench directory (contains pqc_bench/, grading/, experiments/)
    manifest: Path  # frozen dataset JSONL the evaluator validates predictions against
    python: str = sys.executable
    timeout_s: float = 3600.0  # per instance, enforced by the evaluator

    def _command(self, *args: str) -> list[str]:
        return [
            self.python,
            "-m",
            "pqc_bench.evaluate",
            "--manifest",
            str(self.manifest),
            "--timeout",
            str(self.timeout_s),
            *args,
        ]

    def _run(self, command: list[str], log: Path, wall_timeout_s: float) -> int:
        env = {**os.environ, "PYTHONPATH": str(self.root)}
        log.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                command,
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                timeout=wall_timeout_s,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise EvaluatorError(f"evaluator did not complete: {exc}") from exc
        write_text(
            log,
            f"$ {' '.join(command)}\n=== stdout ===\n{proc.stdout}\n=== stderr ===\n{proc.stderr}",
        )
        return proc.returncode

    def evaluate(
        self,
        patches: Mapping[str, str],
        output: Path,
        *,
        log: Path,
        scrubbed_image: str | None = None,
    ) -> int:
        """Grade patches (instance_id -> text) with Docker; candidates never get network."""
        if not patches:
            raise ValueError("no predictions to evaluate")
        predictions = output.with_name(output.name + ".predictions.jsonl")
        write_text(
            predictions,
            "".join(
                json.dumps({"instance_id": iid, "model_patch": patch}) + "\n"
                for iid, patch in sorted(patches.items())
            ),
        )
        args = ["--predictions", str(predictions), "--output", str(output)]
        if scrubbed_image:
            if len(patches) != 1:
                raise ValueError("a scrubbed image grades one instance at a time")
            args += ["--scrubbed-image", scrubbed_image]
        wall = self.timeout_s * len(patches) + 600
        return self._run(self._command(*args), log, wall)

    def score_run_dir(self, instance_id: str, run_dir: Path, output: Path, *, log: Path) -> int:
        """Score an existing R3 run without Docker (used to check the bridge on gold runs)."""
        args = ["--instance-id", instance_id, "--run-dir", str(run_dir), "--output", str(output)]
        return self._run(self._command(*args), log, 600)


def reference_image_id(root: Path, reference_rel: str) -> str:
    """The local Docker image ID the frozen reference was produced with."""
    reference = json.loads((root / reference_rel).read_text(encoding="utf-8"))
    return str(reference["image_id"])


def ensure_image(base_image: str, expected_id: str) -> str:
    """Pull the base image by digest if missing and check its ID matches the reference's."""

    def local_id() -> str | None:
        proc = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", expected_id],
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip() if proc.returncode == 0 else None

    if base_image.startswith("sha256:") and base_image != expected_id:
        raise EvaluatorError("local image ID differs from the execution reference")
    try:
        found = local_id()
        if found is None and base_image.startswith("sha256:"):
            raise EvaluatorError("local image is missing; rebuild with replication/build_images.py")
        if found is None:
            pull = subprocess.run(["docker", "pull", base_image], capture_output=True, text=True)
            if pull.returncode != 0:
                raise EvaluatorError(f"cannot pull {base_image}: {pull.stderr.strip()[-300:]}")
            found = local_id()
    except OSError as exc:
        raise EvaluatorError(f"docker is not available: {exc}") from exc
    if found != expected_id:
        raise EvaluatorError(f"{base_image} does not provide the reference image {expected_id}")
    return found


def read_evaluation(output: Path, instance_id: str) -> dict[str, Any]:
    path = output / instance_id / EVALUATION_FILE
    if not path.is_file():
        raise EvaluatorError(f"no {EVALUATION_FILE} for {instance_id} in {output}")
    return json.loads(path.read_text(encoding="utf-8"))


def grade_patches(
    evaluator: Evaluator,
    patches: Mapping[str, str | None],
    output: Path,
) -> dict[str, tuple[GradeOutcome, dict[str, Any] | None]]:
    """Grade patches; empty or missing ones are classified without running anything."""
    runnable = {iid: p for iid, p in patches.items() if p is not None and p.strip()}
    results: dict[str, tuple[GradeOutcome, dict[str, Any] | None]] = {
        iid: (classify({}, patch_text=p), None) for iid, p in patches.items() if iid not in runnable
    }
    if runnable:
        evaluator.evaluate(runnable, output, log=output.with_name(output.name + ".log"))
        for iid, patch in runnable.items():
            report = read_evaluation(output, iid)
            results[iid] = (classify(report, patch_text=patch), report)
    return results


def summarize(outcomes: Iterable[GradeOutcome]) -> dict[str, Any]:
    """Resolved rate over scored outcomes, plus the mean FAIL_TO_PASS pass rate."""
    scored = [o for o in outcomes if o.verdict.is_scored]
    rates = [o.f2p.pass_rate or 0.0 for o in scored]
    return {
        "scored": len(scored),
        "resolved": sum(o.resolved for o in scored),
        "resolved_rate": (sum(o.resolved for o in scored) / len(scored)) if scored else None,
        "mean_f2p_pass_rate": (sum(rates) / len(rates)) if rates else None,
    }
