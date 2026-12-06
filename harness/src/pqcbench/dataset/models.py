"""Validated instance views. Patches are referenced by path, never held in memory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Execution:
    """How the frozen PR tests are run inside the task image."""

    test_command: str
    parser: str
    base_image: str  # pinned registry reference or local ``sha256:...`` image ID
    recipe_digest: str


@dataclass(frozen=True)
class Grading:
    """Where the frozen case-level reference and the grading adapter live."""

    mode: str
    reference: str
    reference_sha256: str
    adapter: str


@dataclass(frozen=True)
class Validation:
    """The R2/R3 validation record (``pqc_bench`` minus execution and grading)."""

    validated_at: str
    language: str  # patch/build adapter label, not the repository language
    counts: dict[str, int]
    categories: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class InterfaceItem:
    name: str
    kind: str
    location: str
    description: str


@dataclass(frozen=True)
class TaskSpec:
    """Model-visible task text: one of the instance's ``issue`` / ``acvp_issue`` objects."""

    problem_statement: str
    requirements: tuple[str, ...]
    interface: tuple[InterfaceItem, ...]


@dataclass(frozen=True)
class Instance:
    instance_id: str
    repo: str
    number: str
    title: str
    pr_url: str
    base_commit: str
    language: str
    fail_to_pass: tuple[str, ...]
    pass_to_pass: tuple[str, ...]
    execution: Execution
    grading: Grading
    validation: Validation
    issue: TaskSpec  # correctness setting
    acvp_issue: TaskSpec  # conformance setting
    patch_path: Path
    test_patch_path: Path
    acvp_patch_path: Path  # may be an empty file: some PRs need nothing beyond ``patch``
    metadata_path: Path
    forbidden_commits: tuple[str, ...] = field(default=())

    @property
    def graded_tests(self) -> tuple[str, ...]:
        """Every case the correctness verdict requires to pass."""
        return self.fail_to_pass + self.pass_to_pass

    @property
    def has_acvp_patch(self) -> bool:
        return self.acvp_patch_path.stat().st_size > 0

    def reference_patches(self, conformance: bool) -> tuple[Path, ...]:
        """Reference patches in application order; ``acvp_patch`` applies on top of ``patch``."""
        if conformance and self.has_acvp_patch:
            return (self.patch_path, self.acvp_patch_path)
        return (self.patch_path,)
