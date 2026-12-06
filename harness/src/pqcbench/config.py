"""Run configuration.

The fingerprint covers everything that changes what an agent sees or how it is scored, so
resume never mixes results from different settings. Operational knobs are excluded.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from pqcbench.io_atomic import canonical_json, sha256_text


class Setting(StrEnum):
    CORRECTNESS = "correctness"
    CONFORMANCE = "conformance"


class SpecAccess(StrEnum):
    RAG = "rag"
    FILES = "files"
    RAG_AND_FILES = "rag+files"
    NONE = "none"

    @property
    def uses_rag(self) -> bool:
        return self in (SpecAccess.RAG, SpecAccess.RAG_AND_FILES)

    @property
    def uses_files(self) -> bool:
        return self in (SpecAccess.FILES, SpecAccess.RAG_AND_FILES)

    @property
    def tag(self) -> str:
        """Short label used in run IDs."""
        return {"rag": "rag", "files": "files", "rag+files": "ragfiles", "none": "nospec"}[
            self.value
        ]


class TaskDetail(StrEnum):
    FULL = "full"  # problem statement, requirements and interface
    STATEMENT = "statement"  # problem statement only

    @property
    def tag(self) -> str:
        """Run-ID suffix after the spec-access tag."""
        return "" if self is TaskDetail.FULL else "-stmt"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderRouting(_Strict):
    only: tuple[str, ...]
    allow_fallbacks: bool = False
    require_parameters: bool = True

    @field_validator("only")
    @classmethod
    def _non_empty(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("provider.only must name at least one provider")
        return value


class Pricing(_Strict):
    """USD per million tokens."""

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    cache_read_per_mtok: float | None = Field(default=None, ge=0)


Modality = Literal["text", "image", "file"]


class ModelProfile(_Strict):
    name: str
    litellm_model: str
    provider: ProviderRouting
    pricing: Pricing | None = None
    temperature: float | None = None
    reasoning_effort: Literal["low", "medium", "high", "xhigh"] | None = None
    max_output_tokens: int | None = Field(default=None, gt=0)
    input_modalities: tuple[Modality, ...] = ("text",)
    context_tokens: int | None = Field(default=None, gt=0)
    released: date | None = None

    @property
    def openrouter_id(self) -> str:
        return self.litellm_model.removeprefix("openrouter/")

    @property
    def supports_images(self) -> bool:
        return "image" in self.input_modalities

    @property
    def supports_files(self) -> bool:
        return "file" in self.input_modalities

    @field_validator("input_modalities")
    @classmethod
    def _text_required(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if "text" not in value:
            raise ValueError("input_modalities must include 'text'")
        return value

    @field_validator("litellm_model")
    @classmethod
    def _openrouter_only(cls, value: str) -> str:
        if not value.startswith("openrouter/"):
            raise ValueError("use 'openrouter/<vendor>/<model>'")
        if value.endswith(":online"):
            raise ValueError("':online' variants add web search and are not allowed")
        return value


class Limits(_Strict):
    max_iterations: int = Field(default=150, gt=0)
    wall_time_s: int = Field(default=3 * 3600, gt=0)
    command_timeout_s: int = Field(default=20 * 60, gt=0)
    agent_startup_timeout_s: int = Field(default=300, gt=0)
    llm_timeout_s: int = Field(default=600, gt=0)
    llm_num_retries: int = Field(default=6, ge=0)
    cost_per_instance_usd: float = Field(default=4.0, gt=0)
    max_continue_prompts: int = Field(default=3, ge=0)
    # OpenHands' summarizing condenser: summarise older history past either limit.
    condenser_max_steps: int = Field(default=75, gt=2)  # one step = an action and its observation
    condenser_max_tokens: int | None = Field(default=400_000, gt=0)
    infra_attempts: int = Field(default=3, gt=0)


class RetrievalConfig(_Strict):
    max_k: int = Field(default=3, gt=0, le=10)  # pages per search; each page is an image
    calls_per_instance: int = Field(default=25, ge=0)
    images: bool = True  # send page images to models with image input, else extracted text
    # None keeps every page image until the condenser summarises it, so the prompt prefix (and
    # its cache) is never rewritten mid-run; a number caps the newest images kept per request.
    images_in_context: int | None = Field(default=None, gt=0)


class Resources(_Strict):
    host_reserve_gb: float = Field(default=3.0, ge=0)
    retrieval_on_host: bool = True
    retrieval_service_gb: float = Field(default=5.0, ge=0)
    agent_server_overhead_gb: float = Field(default=1.0, ge=0)
    min_container_gb: float = Field(default=4.0, gt=0)
    peak_multiplier: float = Field(default=1.5, ge=1.0)


_OPERATIONAL = ("run_name", "global_cost_cap_usd", "instances", "resources")


class RunSpec(_Strict):
    """One model on one setting, ``samples`` attempts per instance."""

    run_name: str
    setting: Setting
    model: ModelProfile
    samples: int = Field(default=1, gt=0)
    instances: tuple[str, ...] = ()
    spec_access: SpecAccess = SpecAccess.RAG
    task_detail: TaskDetail = TaskDetail.FULL
    limits: Limits = Limits()
    retrieval: RetrievalConfig = RetrievalConfig()
    resources: Resources = Resources()
    global_cost_cap_usd: float | None = Field(default=None, gt=0)
    allow_pending_audit: bool = False

    def fingerprint_payload(self, *, template_sha256: str) -> dict[str, Any]:
        data = self.model_dump(mode="json")
        for key in _OPERATIONAL:
            data.pop(key, None)
        data["template_sha256"] = template_sha256
        return data

    def fingerprint(self, *, template_sha256: str) -> str:
        return sha256_text(
            canonical_json(self.fingerprint_payload(template_sha256=template_sha256))
        )

    def default_run_id(self, *, template_sha256: str, today: date | None = None) -> str:
        day = (today or date.today()).strftime("%Y%m%d")
        return (
            f"{day}-{self.spec_access.tag}{self.task_detail.tag}-"
            f"{self.fingerprint(template_sha256=template_sha256)[:8]}"
        )


def _read_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping")
    return data


def load_model_profile(path: Path) -> ModelProfile:
    return ModelProfile.model_validate(_read_yaml(path))


def load_run_spec(
    path: Path, *, models_dir: Path | None = None, model: str | None = None
) -> RunSpec:
    """``model`` (a profile name) overrides the file's model."""
    data = _read_yaml(path)
    if model is not None:
        data["model"] = model
    if isinstance(data.get("model"), str):
        directory = models_dir or path.parent.parent / "models"
        data["model"] = load_model_profile(directory / f"{data['model']}.yaml").model_dump(
            mode="json"
        )
    return RunSpec.model_validate(data)


class Experiment(_Strict):
    """Every listed model on every listed setting."""

    name: str
    models: tuple[str, ...]
    settings: tuple[Setting, ...]
    runs: dict[Setting, str]  # setting -> file in configs/runs
    samples: int = Field(default=1, gt=0)
    instances: tuple[str, ...] = ()
    spec_access: SpecAccess | None = None
    task_detail: TaskDetail | None = None
    cost_per_instance_usd: float | None = Field(default=None, gt=0)  # overrides the run spec

    @field_validator("models")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate model in experiment")
        return value


def load_experiment(path: Path) -> Experiment:
    experiment = Experiment.model_validate(_read_yaml(path))
    missing = [s for s in experiment.settings if s not in experiment.runs]
    if missing:
        raise ValueError(f"{path}: no run spec for settings {missing}")
    return experiment


def _pick(requested: Iterable[str] | None, available: Iterable[str], what: str) -> list[str]:
    available = list(available)
    if not requested:
        return available
    chosen = list(requested)
    unknown = sorted(set(chosen) - set(available))
    if unknown:
        raise ValueError(f"{what} not in the experiment: {unknown}")
    return chosen


def expand_experiment(
    path: Path,
    *,
    models: Iterable[str] | None = None,
    settings: Iterable[str] | None = None,
    instances: Iterable[str] | None = None,
) -> list[RunSpec]:
    """One RunSpec per (setting, model), optionally narrowed to a subset."""
    experiment = load_experiment(path)
    runs_dir = path.parent.parent / "runs"
    chosen_settings = _pick(settings, [s.value for s in experiment.settings], "settings")
    chosen_models = _pick(models, experiment.models, "models")
    specs = []
    for setting in chosen_settings:
        for model in chosen_models:
            run = load_run_spec(runs_dir / experiment.runs[Setting(setting)], model=model)
            if run.setting.value != setting:
                raise ValueError(f"{experiment.runs[Setting(setting)]} is not a {setting} run")
            update: dict[str, Any] = {"samples": experiment.samples}
            if experiment.spec_access is not None:
                update["spec_access"] = experiment.spec_access
            if experiment.task_detail is not None:
                update["task_detail"] = experiment.task_detail
            if experiment.cost_per_instance_usd is not None:
                update["limits"] = run.limits.model_copy(
                    update={"cost_per_instance_usd": experiment.cost_per_instance_usd}
                )
            if instances:
                update["instances"] = tuple(instances)
            elif experiment.instances:
                update["instances"] = experiment.instances
            specs.append(run.model_copy(update=update))
    return specs
