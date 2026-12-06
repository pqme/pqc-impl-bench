"""Turning a finished phase into recorded JSON and CSV."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .config import EXIT_RE, PHASES

from .helpers import atomic_json

def read_suite_result(workdir: Path, runner_exit: int | None, command: str) -> dict[str, Any]:
    report_path = workdir / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    phase_exits: dict[str, int | None] = {}
    for phase in PHASES:
        path = workdir / f"{phase}.log"
        match = EXIT_RE.search(path.read_text(encoding="utf-8")) if path.exists() else None
        phase_exits[phase] = int(match.group(1)) if match else None
    return {
        "runner_exit": runner_exit,
        "command": command,
        "workdir": str(workdir),
        "report": report,
        "phase_exit_codes": phase_exits,
    }


def flatten_result(result: dict[str, Any]) -> dict[str, Any]:
    focused = result.get("focused") or {}
    broad = result.get("broad") or {}
    focused_report = focused.get("report") or {}
    broad_report = broad.get("report") or {}
    return {
        "instance_id": result["instance_id"],
        "status": result.get("status"),
        "focused_runner_exit": focused.get("runner_exit"),
        "focused_valid": focused_report.get("valid"),
        "focused_r3_exit": (focused.get("phase_exit_codes") or {}).get("r3_test_and_fix"),
        "broad_runner_exit": broad.get("runner_exit"),
        "broad_valid": broad_report.get("valid"),
        "broad_r3_exit": (broad.get("phase_exit_codes") or {}).get("r3_test_and_fix"),
        "image_id": (result.get("image") or {}).get("id"),
        "ghcr_ok": (result.get("ghcr") or {}).get("ok") if "ghcr" in result else "",
        "result_file": result.get("result_file"),
    }


def write_summary(run_dir: Path, results: list[dict[str, Any]]) -> None:
    atomic_json(run_dir / "summary.json", results)
    rows = [flatten_result(item) for item in results]
    fieldnames = list(rows[0]) if rows else ["instance_id", "status"]
    tmp = run_dir / "summary.csv.tmp"
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(run_dir / "summary.csv")
