"""Outcome vocabulary for ACVP conformance runs.

Three outcomes, never two. A run can fail in a way that says *nothing* about
the implementation's correctness: the driver could not reach the algorithm at
all because the scheme is not registered or the entry point is absent. Scoring
that as "0% conformant" would mark a correct implementation as broken, which is
the single most dangerous failure mode of a conformance harness — so it gets
its own status rather than a zero.

    COMPLETED  the driver answered every case; a conformance rate is meaningful
    NOT_RUN    the implementation does not expose what ACVP needs; NO rate
    ERROR      the harness itself broke (docker, timeout, malformed JSON)

`ConformanceReport.conformance_rate` is None unless the status is COMPLETED.
Callers must never substitute 0.0 for it: aggregate NOT_RUN separately and
report it as its own number ("12% of patches were not gradeable").

NOT_RUN and ERROR are kept apart on purpose. NOT_RUN is an expected, legitimate
result about the *implementation*; ERROR is a defect in *our* tooling. Merging
them would let harness bugs masquerade as un-gradeable patches.

## Why NOT_RUN is signalled in the output, not the exit code

An earlier design had drivers exit 2 for NOT_RUN. That was unsound: a Go
runtime panic also exits 2, and so does Python's argparse on a usage error. A
crashing implementation would have been filed as "not gradeable" instead of
"broken" — silently removing real failures from the denominator, which is the
exact inversion of what this module exists to prevent.

So a driver now reports NOT_RUN *in its stdout*, and must still exit 0:

    {"acvpStatus": "NOT_RUN", "reason": "scheme ML-KEM-512 is not registered"}

Any non-zero exit is an ERROR, whatever the code. A crash cannot forge a
document it never got far enough to print.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

# The only exit code a driver may use to claim it produced output. Everything
# else - panic (Go exits 2), segfault, missing binary, argparse misuse - is an
# ERROR, so no accident can impersonate a deliberate result.
EXIT_COMPLETED = 0

# Sentinel a driver prints (and exits 0) to say the algorithm is unreachable.
NOT_RUN_KEY = "acvpStatus"
NOT_RUN_VALUE = "NOT_RUN"
NOT_RUN_REASON_KEY = "reason"

# Limit the legacy failure preview; the cases list retains every graded result.
MAX_RECORDED_FAILURES = 20


class RunStatus(str, Enum):
    """Why a conformance run ended. See the module docstring."""

    COMPLETED = "COMPLETED"
    NOT_RUN = "NOT_RUN"
    ERROR = "ERROR"


@dataclass(frozen=True)
class CaseResult:
    """One ACVP test case, identified the way NIST identifies it."""

    tg_id: int
    tc_id: int
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "tgId": self.tg_id,
            "tcId": self.tc_id,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass
class ConformanceReport:
    """The result of validating one implementation against one vector set."""

    instance_id: str
    algorithm: str
    image: str
    status: RunStatus
    total: int = 0
    passed: int = 0
    failed: int = 0
    failures: list[CaseResult] = field(default_factory=list)
    # Populated for NOT_RUN and ERROR: the driver's own explanation, or ours.
    detail: str = ""
    # Provenance, so a stored report can be re-checked years later.
    vectors_commit: str = ""
    interface_stability: str = ""
    interface_contract: str = ""
    interface_issue: str = ""
    # SHA-256 of the patch that was applied, or "" for an unpatched base run.
    # Without it a conformance score cannot be traced back to the prediction
    # that produced it, which makes model-patch results unauditable.
    patch_sha256: str = ""
    run_at: str = ""
    # Distinguishes what was validated: "base", "gold", a caller-supplied
    # label, or "patch-<digest>". Without it every run of an instance writes to
    # the same path, so grading several models would keep only the last.
    run_id: str = "base"
    # ACVP functions actually graded, and how many published cases were left
    # out because the driver does not claim them. Recorded so a narrowed scope
    # is visible in the result rather than implied by a smaller total.
    scope_filter: dict[str, list[str]] = field(default_factory=dict)
    excluded_cases: int = 0
    excluded_note: str = ""
    # How many cases NIST publishes for this vector set, whether or not this
    # driver claims them. `total` counts only what was graded, so without this
    # a narrowed run looks like full coverage of a smaller set.
    published_cases: int = 0
    # True when the instance/vector-set eligibility check was overridden. A
    # forced pairing may measure unrelated code, so it must stay visible in the
    # stored result rather than looking like a verified one.
    pairing_forced: bool = False
    # True only when strict gold-patch application failed and the explicitly
    # configured context-free compatibility retry actually succeeded.
    patch_context_relaxed: bool = False
    # All graded cases, including passes and failures beyond the preview cap.
    # Empty when no grading occurred; excluded cases have no fabricated verdict.
    cases: list[CaseResult] = field(default_factory=list)

    @property
    def conformance_rate(self) -> float | None:
        """Percentage of cases passed, or None when the run produced no verdict.

        Deliberately None (not 0.0) for NOT_RUN and ERROR — see the module
        docstring. Callers that average these must skip the Nones.
        """
        if self.status is not RunStatus.COMPLETED or self.total == 0:
            return None
        return 100.0 * self.passed / self.total

    @property
    def gradeable(self) -> bool:
        return self.status is RunStatus.COMPLETED

    @property
    def full_scope(self) -> bool:
        """True when every published case was graded.

        A conformance rate means different things either side of this: over the
        whole vector set it is conformance for that ACVP mode; over a narrowed
        scope it is conformance for the part the driver claims, and says
        nothing about the rest.
        """
        return self.excluded_cases == 0

    def to_dict(self) -> dict:
        rate = self.conformance_rate
        return {
            "instance_id": self.instance_id,
            "algorithm": self.algorithm,
            "image": self.image,
            "status": self.status.value,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "conformance_rate": None if rate is None else round(rate, 2),
            "detail": self.detail,
            "vectors_commit": self.vectors_commit,
            "interface_stability": self.interface_stability,
            "interface_contract": self.interface_contract,
            "interface_issue": self.interface_issue,
            "patch_sha256": self.patch_sha256,
            "run_at": self.run_at,
            "run_id": self.run_id,
            "scope_filter": self.scope_filter,
            "excluded_cases": self.excluded_cases,
            "excluded_note": self.excluded_note,
            "published_cases": self.published_cases,
            "pairing_forced": self.pairing_forced,
            "patch_context_relaxed": self.patch_context_relaxed,
            "failures": [c.to_dict() for c in self.failures[:MAX_RECORDED_FAILURES]],
            "cases": [c.to_dict() for c in self.cases],
        }
