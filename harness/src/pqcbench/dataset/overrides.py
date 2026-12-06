"""Per-instance operational overrides (timeouts, memory). They never change what is graded."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InstanceOverride(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    command_timeout_s: int | None = Field(default=None, gt=0)
    grade_timeout_s: int | None = Field(default=None, gt=0)
    memory_gb: float | None = Field(default=None, gt=0)
    min_host_ram_gb: float | None = Field(default=None, gt=0)
    # Extra globs (repo-relative) treated as test code when resetting the test surface.
    test_globs: tuple[str, ...] = ()
    # Run with network while building task-base, to cache dependencies the gold patch needs.
    warm_commands: tuple[str, ...] = ()
    extra_env: dict[str, str] = Field(default_factory=dict)
    history_mode: Literal["keep-to-base", "snapshot"] = "keep-to-base"
    notes: str = ""


DEFAULT = InstanceOverride()


def load_overrides(path: Path) -> dict[str, InstanceOverride]:
    if not path.is_file():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    instances = data.get("instances", {})
    return {iid: InstanceOverride.model_validate(cfg) for iid, cfg in instances.items()}
