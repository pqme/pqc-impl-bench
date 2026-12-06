"""Deriving one column value from a row."""

from __future__ import annotations

from pqc_bench.report import normalize_transition_names

import json
from collections import Counter
from pathlib import Path

from pqc_bench.jsonl import iter_lines

from .config import (
    ANNOTATION_COLS,
    DATASET_RELATIONS,
    TEMPORARILY_DISABLED_INSTANCE_IDS,
    _EXT_LANG,
    _LANGUAGE_BY_INSTANCE,
)
from pqc_bench.taxonomy import pqc_relation
from .patch_stats import patch_statistics
def build_language_map(repo_root: Path) -> dict[str, str]:
    """instance_id -> 'Rust'/'C' from which source kept-list it came from.

    GitHub's `prPrimaryLanguage` is diff-detected and noisy ("Markdown", "C/C++
    Header", ...), so the reliable signal is the curated single-language dataset
    the instance was drawn from.
    """
    sources = {
        "Rust": ["filters/v8/rust_single_language.kept_prs.jsonl",
                 "filters/v8/rust_single_language.kept_prs_test.jsonl"],
        "C": ["filters/v8/c_single_language.kept_prs.jsonl"],
        "Go": ["filters/v8/go_single_language.kept_prs.jsonl"],
    }
    out: dict[str, str] = {}
    for lang, paths in sources.items():
        for rel in paths:
            p = repo_root / rel
            if not p.exists():
                continue
            for line in iter_lines(p):
                if not line.strip():
                    continue
                try:
                    iid = json.loads(line).get("instance_id")
                except json.JSONDecodeError:
                    continue
                if iid:
                    out[iid] = lang
    return out


def _lang_from_files(row: dict) -> str:
    """Infer language from the dominant *code* file extension in the diff.

    More reliable than GitHub's prPrimaryLanguage, which can report a data/doc
    extension (JSON, Markdown) when those dominate the changed-lines count.
    """
    exts: Counter = Counter()
    paths = row.get("changedFilePaths") or []
    if not paths and row.get("patch"):
        _, paths = patch_statistics(row["patch"])
    for path in paths:
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if ext in _EXT_LANG:
            exts[ext] += 1
    if exts:
        return _EXT_LANG[exts.most_common(1)[0][0]]
    return (row.get("prPrimaryLanguage") or "").strip() or "unknown"


def language_of(row: dict, lang_map: dict[str, str]) -> str:
    """Use explicit task language, then source keep-list, then file inference."""
    iid = row.get("instance_id")
    if iid in _LANGUAGE_BY_INSTANCE:
        return _LANGUAGE_BY_INSTANCE[iid]
    if iid in lang_map:
        return lang_map[iid]
    return _lang_from_files(row)


def flip_type(row: dict) -> str:
    """Classify the evaluation-target composition from the category counts.

    - runtime-flip : strict R2_FAIL_TO_R3_PASS only (reported FAILED at R2, passed at
                     R3).
    - fix-enabled  : R2_NOT_RUN_TO_R3_PASS only (the test could not compile/run at R2, e.g. it
                     calls an API the fix adds).
    - mixed        : both present (e.g. a suite where some cases flip and others are
                     newly enabled).
    The remark is unreliable (it's only set for the pure fix-enabled case), so we
    derive this from pqc_bench.counts.
    """
    c = normalize_transition_names((row.get("pqc_bench") or {}).get("counts") or {})
    strict = c.get("R2_FAIL_TO_R3_PASS", 0)
    only_r3 = c.get("R2_NOT_RUN_TO_R3_PASS", 0)
    if strict and only_r3:
        return "mixed"
    if only_r3:
        return "fix-enabled"
    if strict:
        return "runtime-flip"
    return "unknown"


def select_dataset_instances(instances: list[dict], dataset: str) -> list[dict]:
    """Apply the optional PQC-relation filter for a configured dataset mode."""
    if any(
        row.get("instance_id") in TEMPORARILY_DISABLED_INSTANCE_IDS
        for row in instances
    ):
        instances = [
            row
            for row in instances
            if row.get("instance_id") not in TEMPORARILY_DISABLED_INSTANCE_IDS
        ]
    relation = DATASET_RELATIONS.get(dataset)
    if relation is None:
        return instances
    return [row for row in instances if pqc_relation(row) == relation]


def annotation_values(ann: dict | None) -> dict:
    a = (ann or {}).get("annotation", {}) if ann else {}
    return {col: a.get(key, "") for col, key in ANNOTATION_COLS}


# ------------------------------------------------------------------- row build
