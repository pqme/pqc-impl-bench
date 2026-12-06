"""Per-run ``summary.json`` and ``summary.csv`` built from the attempt records on disk."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pqcbench.io_atomic import write_json, write_text
from pqcbench.orchestrate.layout import Phase


def _load(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _stage_seconds(attempt_dir: Path) -> dict[str, float]:
    data = _load(attempt_dir / "timings.json") or {}
    out: dict[str, float] = {}
    for scope in ("instance", "attempt"):
        for name, value in (data.get(scope) or {}).items():
            out[f"{scope}.{name}"] = float(value.get("seconds", 0.0))
    return out


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rows(run_dir: Path, phase: Phase) -> list[dict[str, Any]]:
    record_file = "prediction.json" if phase is Phase.INFERENCE else "result.json"
    rows = []
    for attempt in sorted(run_dir.glob("*/s*")):
        if not attempt.is_dir():
            continue
        row: dict[str, Any] = {"instance_id": attempt.parent.name, "sample": attempt.name[1:]}
        record = _load(attempt / record_file)
        failure = _load(attempt / "failure.json")
        if record is None:
            row["status"] = "failed" if failure else "missing"
            row["failure"] = (failure or {}).get("message", "")[:200]
        elif phase is Phase.INFERENCE:
            llm, cost = record.get("llm", {}), record.get("cost", {})
            usd = cost.get("gateway_usd")
            row |= {
                "status": record["exit_status"],
                "iterations": record.get("iterations", 0),
                "cost_usd": usd if usd is not None else cost.get("sdk_usd"),
                "prompt_tokens": llm.get("prompt_tokens", 0),
                "completion_tokens": llm.get("completion_tokens", 0),
                "patch_bytes": record.get("patch_stats", {}).get("bytes", 0),
                "spec_calls": record.get("retrieval", {}).get("tool_calls", 0),
                "spec_served": record.get("retrieval", {}).get("served", 0),
                "spec_repeated": record.get("retrieval", {}).get("repeated_queries", 0),
                "spec_limit_hit": record.get("retrieval", {}).get("refused_limit", 0) > 0,
                "spec_images_dropped_max": record.get("retrieval", {}).get("images_dropped_max", 0),
            }
        else:
            pr, acvp = record.get("pr_cases") or {}, record.get("acvp") or {}
            row |= {
                "status": record["verdict"],
                "resolved": record["resolved"],
                "scored": record["scored"],
                "pr_passed": pr.get("passed"),
                "pr_total": pr.get("total"),
                "acvp_passed": acvp.get("passed"),
                "acvp_total": acvp.get("total"),
                "existing_tests_modified": record.get("existing_tests_modified", False),
            }
        row |= _stage_seconds(attempt)
        rows.append(row)
    return rows


def _rate(passed: Any, total: Any) -> float | None:
    return passed / total if isinstance(total, int) and total and passed is not None else None


def summarize(rows: list[dict[str, Any]], phase: Phase) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "attempts": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "failures": sum(r["status"] in ("failed", "missing") for r in rows),
    }
    stage_names = sorted({k for r in rows for k in r if k.startswith(("instance.", "attempt."))})
    summary["mean_seconds"] = {
        name: _mean([r[name] for r in rows if name in r]) for name in stage_names
    }
    if phase is Phase.INFERENCE:
        costs = [r["cost_usd"] for r in rows if isinstance(r.get("cost_usd"), int | float)]
        summary |= {
            "total_cost_usd": sum(costs),
            "mean_cost_usd": _mean(costs),
            "prompt_tokens": sum(r.get("prompt_tokens", 0) for r in rows),
            "completion_tokens": sum(r.get("completion_tokens", 0) for r in rows),
            "mean_iterations": _mean([r["iterations"] for r in rows if "iterations" in r]),
            "spec_calls": sum(r.get("spec_calls", 0) for r in rows),
            "mean_spec_calls": _mean([r["spec_calls"] for r in rows if "spec_calls" in r]),
            "spec_repeated_queries": sum(r.get("spec_repeated", 0) for r in rows),
            "attempts_hitting_spec_limit": sum(bool(r.get("spec_limit_hit")) for r in rows),
            "attempts_with_images_dropped": sum(
                bool(r.get("spec_images_dropped_max")) for r in rows
            ),
        }
    else:
        scored = [r for r in rows if r.get("scored")]
        pr = [x for r in scored if (x := _rate(r.get("pr_passed"), r.get("pr_total"))) is not None]
        acvp = [
            x for r in scored if (x := _rate(r.get("acvp_passed"), r.get("acvp_total"))) is not None
        ]
        summary |= {
            "scored": len(scored),
            "resolved": sum(bool(r["resolved"]) for r in scored),
            "resolved_rate": _mean([float(bool(r["resolved"])) for r in scored]),
            "mean_pr_case_pass_rate": _mean(pr),
            "mean_acvp_pass_rate": _mean(acvp),
            "existing_tests_modified": sum(bool(r.get("existing_tests_modified")) for r in rows),
        }
    return summary


SEARCH_COLUMNS = ["instance_id", "sample", "n", "query", "k", "status", "count", "repeated",
                  "rank", "doc", "page", "score"]  # fmt: skip


def search_rows(run_dir: Path) -> list[dict[str, Any]]:
    """One row per retrieved page (or per search that returned none), in call order."""
    rows = []
    for attempt in sorted(run_dir.glob("*/s*")):
        record = _load(attempt / "prediction.json") or {}
        for search in (record.get("retrieval") or {}).get("searches") or []:
            base = {"instance_id": attempt.parent.name, "sample": attempt.name[1:]}
            base |= {k: search.get(k) for k in ("n", "query", "k", "status", "count", "repeated")}
            hits = search.get("hits") or []
            if not hits:
                rows.append(base)
            for rank, hit in enumerate(hits, 1):
                rows.append(base | {"rank": rank, "doc": hit.get("doc"), "page": hit.get("page"),
                                    "score": hit.get("score")})  # fmt: skip
    return rows


def write_summaries(run_dir: Path, phase: Phase) -> dict[str, Any]:
    rows = _rows(run_dir, phase)
    if phase is Phase.INFERENCE:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=SEARCH_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(search_rows(run_dir))
        write_text(run_dir / "spec_searches.csv", buffer.getvalue())
    summary = summarize(rows, phase)
    write_json(run_dir / "summary.json", summary)
    columns = list(dict.fromkeys(k for r in rows for k in r))
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    write_text(run_dir / "summary.csv", buffer.getvalue())
    return summary
