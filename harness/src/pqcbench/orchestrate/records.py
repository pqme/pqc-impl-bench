"""Record schemas written by inference and evaluation."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from pqcbench.config import Setting


class ExitStatus(StrEnum):
    """How an agent attempt ended. ``INFRA_ERROR`` is retried and never scored."""

    FINISHED = "finished"
    MAX_ITERATIONS = "max_iterations"
    WALL_TIMEOUT = "wall_timeout"
    COST_CAP = "cost_cap"
    CONTEXT_LIMIT = "context_limit"
    AGENT_ERROR = "agent_error"
    STUCK = "stuck"
    HOST_TOO_SMALL = "host_too_small"
    NO_PREDICTION = "no_prediction"  # infra retries exhausted; counted as unresolved
    INFRA_ERROR = "infra_error"

    @property
    def is_terminal(self) -> bool:
        return self is not ExitStatus.INFRA_ERROR


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatchStats(_Record):
    bytes: int = 0
    files: int = 0
    binary_files: int = 0
    crlf_files: int = 0
    nested_git: bool = False


class LlmUsage(_Record):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class CostRecord(_Record):
    gateway_usd: float | None = None
    sdk_usd: float | None = None
    unknown: bool = False

    @property
    def best_usd(self) -> float | None:
        return self.gateway_usd if self.gateway_usd is not None else self.sdk_usd


class SpecHit(_Record):
    doc: str
    page: int
    score: float | None = None


class SpecSearch(_Record):
    """One search as the gateway saw it, in call order."""

    n: int  # 1-based position among this attempt's searches
    query: str
    k: int | None = None
    status: int | None = None  # 200 answered, 429 limit reached, other codes are errors
    count: int = 0  # pages returned (at most k)
    hits: list[SpecHit] = Field(default_factory=list)
    repeated: bool = False


class RetrievalStats(_Record):
    """spec_search use in one attempt, from the trajectory and the gateway's spec log."""

    tool_calls: int = 0  # times the agent called the tool (including rejected calls)
    served: int = 0  # searches answered by the spec service
    refused_limit: int = 0  # refused because the per-attempt limit was reached
    errors: int = 0  # invalid queries and service failures
    repeated_queries: int = 0  # same query (case and spacing ignored) as an earlier one
    pages_returned: int = 0
    images_dropped_max: int = 0  # most page images the gateway removed from one model request
    searches: list[SpecSearch] = Field(default_factory=list)


class AttemptError(_Record):
    attempt: int
    error_class: str
    message: str
    stage: str | None = None


class Prediction(_Record):
    """Final outcome of one (instance, setting, sample) after all infra retries."""

    instance_id: str
    setting: Setting
    sample: int = Field(ge=0)
    run_id: str
    fingerprint: str
    final: bool = True
    attempts: int = Field(ge=1)
    exit_status: ExitStatus
    model_patch_path: str | None = None  # relative to the run directory
    model_patch_sha256: str | None = None
    patch_stats: PatchStats = PatchStats()
    iterations: int = 0
    wall_s: float = 0.0
    llm: LlmUsage = LlmUsage()
    cost: CostRecord = CostRecord()
    providers_seen: list[str] = Field(default_factory=list)
    continue_prompts: int = 0
    retrieval_calls: int = 0  # searches counted against the limit
    retrieval: RetrievalStats = RetrievalStats()
    errors: list[AttemptError] = Field(default_factory=list)

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.instance_id, self.setting.value, self.sample)


class CaseScore(_Record):
    passed: int = 0
    total: int = 0
    not_run: int = 0

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.passed == self.total


class GradeRecord(_Record):
    """Verdict for one attempt. Conformance needs both scores complete to resolve."""

    instance_id: str
    setting: Setting
    sample: int = Field(ge=0)
    run_id: str
    inference_fingerprint: str
    model_patch_sha256: str | None  # identifies the prediction
    graded_patch_sha256: str | None  # after the test-file policy
    verdict: str
    resolved: bool
    scored: bool
    pr_cases: CaseScore | None = None
    acvp: CaseScore | None = None
    state: str | None = None
    detail: str = ""
    existing_tests_modified: bool = False


class Failure(_Record):
    """An unexpected error in a stage; written as ``failure.json`` next to the outputs."""

    stage: str
    error_class: str
    message: str
