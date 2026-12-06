"""Map the evaluator's ``evaluation.json`` onto one verdict.

``GRADE_INFRA_ERROR`` is the only unscored verdict: grading broke, so the attempt is re-graded.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

# The evaluator's message when a candidate edits a frozen PR test or fixture file
# (pqc_bench.individual_adapters.run.validate_candidate).
TAMPER_MARKER = "candidate modifies frozen PR tests/fixtures"


class Verdict(StrEnum):
    GRADE_INFRA_ERROR = "GRADE_INFRA_ERROR"  # not scored; re-grade
    NO_PREDICTION = "NO_PREDICTION"  # agent attempts exhausted without a patch
    EMPTY_PATCH = "EMPTY_PATCH"
    TEST_TAMPERED = "TEST_TAMPERED"  # candidate edits frozen PR tests/fixtures: rejected
    SETUP_FAILED = "SETUP_FAILED"  # e.g. the candidate does not apply on base + tests
    BUILD_FAILED = "BUILD_FAILED"
    TIMEOUT = "TIMEOUT"
    TESTS_FAILED = "TESTS_FAILED"  # tests ran; at least one target not PASSED
    RESOLVED = "RESOLVED"  # every target PASSED

    @property
    def is_scored(self) -> bool:
        return self is not Verdict.GRADE_INFRA_ERROR


_STATE_VERDICT = {
    "SETUP_ERROR": Verdict.SETUP_FAILED,
    "BUILD_ERROR": Verdict.BUILD_FAILED,
    "TIMED_OUT": Verdict.TIMEOUT,
    "INCOMPLETE": Verdict.TESTS_FAILED,
    "COMPLETE": Verdict.TESTS_FAILED,  # unless every target passed (checked first)
}


@dataclass(frozen=True)
class TargetScore:
    total: int
    passed: int

    @property
    def pass_rate(self) -> float | None:
        return self.passed / self.total if self.total else None


@dataclass(frozen=True)
class GradeOutcome:
    verdict: Verdict
    resolved: bool
    f2p: TargetScore
    p2p: TargetScore
    state: str | None
    detail: str


def _targets(report: dict[str, Any], name: str) -> TargetScore:
    totals = (report.get("targets") or {}).get(name) or {}
    return TargetScore(total=int(totals.get("total", 0)), passed=int(totals.get("PASSED", 0)))


def classify(report: dict[str, Any], *, patch_text: str | None) -> GradeOutcome:
    """Map one ``evaluation.json`` (or the absence of a patch) onto a verdict."""
    zero = TargetScore(0, 0)
    if patch_text is None:
        return GradeOutcome(Verdict.NO_PREDICTION, False, zero, zero, None, "no prediction")
    if not patch_text.strip():
        return GradeOutcome(Verdict.EMPTY_PATCH, False, zero, zero, None, "empty patch")

    status = report.get("status")
    if status == "EVALUATION_ERROR":
        error = str(report.get("error", ""))
        verdict = Verdict.TEST_TAMPERED if TAMPER_MARKER in error else Verdict.GRADE_INFRA_ERROR
        return GradeOutcome(verdict, False, zero, zero, None, error)
    if status != "VALID":
        return GradeOutcome(
            Verdict.GRADE_INFRA_ERROR, False, zero, zero, None, f"status {status!r}"
        )

    f2p, p2p = _targets(report, "FAIL_TO_PASS"), _targets(report, "PASS_TO_PASS")
    state = str(report.get("state"))
    resolved = bool(report.get("resolved"))
    if resolved:
        if f2p.passed != f2p.total or p2p.passed != p2p.total:
            raise ValueError("evaluation says resolved but not every target passed")
        verdict = Verdict.RESOLVED
    else:
        verdict = _STATE_VERDICT.get(state, Verdict.GRADE_INFRA_ERROR)
    detail = "; ".join(str(d) for d in report.get("diagnostics") or [])[:500]
    return GradeOutcome(verdict, resolved, f2p, p2p, state, detail)
