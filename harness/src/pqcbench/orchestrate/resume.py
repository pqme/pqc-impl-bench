"""Decide which attempts of a run are already done.

An attempt is done only if its record is final, matches the current fingerprint, is not an
infra error, and any patch it names still hashes to the recorded value. Anything else is redone.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from pqcbench.io_atomic import sha256_file
from pqcbench.orchestrate.layout import RUN_MANIFEST
from pqcbench.orchestrate.records import GradeRecord, Prediction

PREDICTION_FILE = "prediction.json"
RESULT_FILE = "result.json"


class FingerprintMismatch(RuntimeError):
    """The run directory was created with different behaviour-defining settings."""


@dataclass(frozen=True)
class ResumeDecision:
    done: bool
    reason: str
    prediction: Prediction | None = None


def sample_dir(run_dir: Path, instance_id: str, sample: int) -> Path:
    return run_dir / instance_id / f"s{sample}"


def check_done(run_dir: Path, instance_id: str, sample: int, fingerprint: str) -> ResumeDecision:
    path = sample_dir(run_dir, instance_id, sample) / PREDICTION_FILE
    if not path.is_file():
        return ResumeDecision(False, "no prediction yet")
    try:
        prediction = Prediction.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValidationError) as exc:
        return ResumeDecision(False, f"unreadable prediction: {type(exc).__name__}")
    if not prediction.final:
        return ResumeDecision(False, "prediction not final")
    if prediction.fingerprint != fingerprint:
        return ResumeDecision(False, "fingerprint differs")
    if not prediction.exit_status.is_terminal:
        return ResumeDecision(False, f"non-terminal status {prediction.exit_status.value}")
    if prediction.model_patch_path:
        patch = run_dir / prediction.model_patch_path
        if not patch.is_file():
            return ResumeDecision(False, "patch file missing")
        if sha256_file(patch) != prediction.model_patch_sha256:
            return ResumeDecision(False, "patch hash mismatch")
    return ResumeDecision(True, "done", prediction)


def check_graded(attempt_dir: Path, prediction: Prediction) -> bool:
    """True if a scored result exists for exactly this prediction."""
    path = attempt_dir / RESULT_FILE
    if not path.is_file():
        return False
    try:
        record = GradeRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValidationError):
        return False
    return (
        record.scored
        and record.inference_fingerprint == prediction.fingerprint
        and record.model_patch_sha256 == prediction.model_patch_sha256
    )


def assert_run_fingerprint(run_dir: Path, fingerprint: str) -> None:
    """Refuse to resume into a run created with different settings."""
    manifest = run_dir / RUN_MANIFEST
    if not manifest.is_file():
        return
    recorded = json.loads(manifest.read_text(encoding="utf-8")).get("fingerprint")
    if recorded != fingerprint:
        raise FingerprintMismatch(
            f"{run_dir} was created with fingerprint {recorded}, current settings give "
            f"{fingerprint}; start a new run (--new-run) instead of mixing results"
        )
