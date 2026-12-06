"""Output folders: ``<out>/{inference,evaluation}/<setting>/<model>/<run-id>/<id>/s<k>/``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pqcbench.config import Setting

RUN_MANIFEST = "run.json"


class Phase(StrEnum):
    INFERENCE = "inference"
    EVALUATION = "evaluation"


@dataclass(frozen=True)
class RunPaths:
    out_root: Path
    setting: Setting
    model: str
    run_id: str

    def run_dir(self, phase: Phase) -> Path:
        return self.out_root / phase.value / self.setting.value / self.model / self.run_id

    def attempt_dir(self, phase: Phase, instance_id: str, sample: int) -> Path:
        return self.run_dir(phase) / instance_id / f"s{sample}"


def matching_runs(out_root: Path, setting: Setting, model: str, fingerprint: str) -> list[str]:
    """Inference run IDs created with this fingerprint, newest first."""
    parent = out_root / Phase.INFERENCE.value / setting.value / model
    found = []
    for manifest in parent.glob(f"*/{RUN_MANIFEST}"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("fingerprint") == fingerprint:
            found.append((data.get("created_at", ""), manifest.parent.name))
    return [run_id for _, run_id in sorted(found, reverse=True)]
