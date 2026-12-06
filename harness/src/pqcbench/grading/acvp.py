"""Full-scope ACVP grading of one patch, via `pqc-bench/run_acvp.py --candidate-full-scope`.

It runs every case of the instance's enabled vector sets in a
``--network none`` container from the scrubbed task image, with only the patch applied on the
base commit. A harness fault in the grader is an infrastructure error, never a score.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EXIT_PASSED, EXIT_FAILED = 0, 1


class AcvpGradeError(RuntimeError):
    """The ACVP grader could not produce a score (re-grade; not the candidate's fault)."""


@dataclass(frozen=True)
class AcvpScore:
    status: str  # PASSED or FAILED
    passed: int
    total: int
    not_run: int
    report: dict[str, Any]


@dataclass(frozen=True)
class AcvpGrader:
    root: Path  # the pqc-bench directory
    manifest: Path
    python: str = sys.executable
    timeout_s: float = 7200

    def _env(self) -> dict[str, str]:
        return {**os.environ, "PYTHONPATH": str(self.root)}

    def published_cases(self, instance_id: str) -> int:
        code = (
            "import sys; from pqc_bench.acvp.candidate import PROFILES; "
            "print(PROFILES[sys.argv[1]].published_cases)"
        )
        proc = subprocess.run(
            [self.python, "-c", code, instance_id], cwd=self.root, env=self._env(),
            capture_output=True, text=True,
        )  # fmt: skip
        if proc.returncode != 0:
            raise AcvpGradeError(f"no full-scope ACVP profile for {instance_id}: {proc.stderr}")
        return int(proc.stdout.strip())

    def grade(
        self, instance_id: str, image: str, output: Path, *, log: Path,
        patch: Path | None = None, gold_plus_acvp: bool = False,
    ) -> AcvpScore:  # fmt: skip
        """Grade ``patch`` (or the reference, with ``gold_plus_acvp``) into a new ``output``."""
        argv = [
            self.python, "run_acvp.py", "--candidate-full-scope",
            "--instance-id", instance_id, "--image", image,
            "--output", str(output), "--manifest", str(self.manifest),
            "--timeout", str(int(self.timeout_s)),
        ]  # fmt: skip
        argv += ["--gold-plus-acvp"] if gold_plus_acvp else ["--patch", str(patch)]
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("w", encoding="utf-8") as handle:
            try:
                proc = subprocess.run(
                    argv, cwd=self.root, env=self._env(), stdout=handle,
                    stderr=subprocess.STDOUT, timeout=self.timeout_s + 600,
                )  # fmt: skip
            except subprocess.TimeoutExpired as exc:
                raise AcvpGradeError(f"ACVP grader did not finish: {exc}") from exc
        report_path = output / "report.json"
        if proc.returncode not in (EXIT_PASSED, EXIT_FAILED) or not report_path.exists():
            raise AcvpGradeError(f"ACVP grader exited {proc.returncode}; see {log}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        return AcvpScore(
            status=report["status"],
            passed=int(report["passed_total"]),
            total=int(report["published_total"]),
            not_run=int(report.get("not_run_total", 0)),
            report=report,
        )
