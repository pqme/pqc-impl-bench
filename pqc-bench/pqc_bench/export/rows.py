"""Turning dataset rows into the sheets the workbook holds."""

from __future__ import annotations

from pqc_bench.report import normalize_transition_names


from .config import (
    ANNOTATION_COLS,
    INSTANCE_COLUMNS,
)
from pqc_bench.taxonomy import nist_revision_status, pqc_family, pqc_relation, test_scope

from .fields import annotation_values, flip_type, language_of
def _identifier_sort_key(value: object) -> tuple[int, int, str]:
    """Sort numeric PR/CL IDs before opaque commit identifiers."""
    if isinstance(value, int):
        return (0, value, "")
    text = "" if value is None else str(value)
    try:
        return (0, int(text), "")
    except ValueError:
        return (1, 0, text)


def instance_rows(instances: list[dict], annotations: dict, lang_map: dict) -> list[dict]:
    rows = []
    for r in instances:
        pb = r.get("pqc_bench") or {}
        counts = normalize_transition_names(pb.get("counts") or {})
        key = (r.get("repo"), r.get("number"))
        ann = annotations.get(key)
        row = {
            "instance_id": r.get("instance_id"),
            "repo": r.get("repo"),
            "pr_number": r.get("number"),
            "pr_link": r.get("prUrl"),
            "title": r.get("title"),
            "language": language_of(r, lang_map),
            "pqc_family": (pqc_family(r).replace("SLH-DSA/SPHINCS+", "SLH-DSA")
                           if nist_revision_status(r) == "final-fips" else pqc_family(r)),
            "nist_revision_status": nist_revision_status(r),
            "pqc_relation": pqc_relation(r),
            "base_commit": (r.get("base_commit") or "")[:12],
            "parser": pb.get("parser"),
            "test_scope": test_scope(r),
            "flip_type": flip_type(r),
            # `eval_targets` is the promoted evaluation set (strict R2_FAIL_TO_R3_PASS +
            # R2_NOT_RUN_TO_R3_PASS) = len(top-level FAIL_TO_PASS list). The five category counts
            # below come straight from pqc_bench.counts and are reported separately so
            # strict flips and compile-enabled (R2_NOT_RUN_TO_R3_PASS) cases are not conflated.
            "grading_unit": "individual_cases" if pb.get("grading", {}).get("mode") == "pr_individual_cases" else "grouped_tests",
            "eval_targets": len(r.get("FAIL_TO_PASS") or []),
            "R2_FAIL_TO_R3_PASS": counts.get("R2_FAIL_TO_R3_PASS", 0),
            "R2_NOT_RUN_TO_R3_PASS": counts.get("R2_NOT_RUN_TO_R3_PASS", 0),
            "R2_PASS_TO_R3_PASS": counts.get("R2_PASS_TO_R3_PASS", 0),
            "R2_FAIL_TO_R3_FAIL": counts.get("R2_FAIL_TO_R3_FAIL", 0),
            "R2_PASS_TO_R3_FAIL": counts.get("R2_PASS_TO_R3_FAIL", 0),
            "additions": r.get("additions"),
            "deletions": r.get("deletions"),
            "changed_files": r.get("changedFiles"),
            "validated_at": pb.get("validated_at"),
            "annotated": "yes" if ann else "no",
            "annotation_source": (ann or {}).get("_source", ""),
        }
        row.update(annotation_values(ann))
        rows.append(row)
    rows.sort(key=lambda x: (x["language"], x["repo"], _identifier_sort_key(x["pr_number"])))
    return rows


def project_columns(rows: list[dict], columns: list[str]) -> list[dict]:
    """Select display columns without removing fields needed for summary analysis."""
    return [{column: row.get(column) for column in columns} for row in rows]


def instance_sheets(inst_rows: list[dict], dataset: str) -> dict[str, list[dict]]:
    """Build instance tabs, splitting the combined direct export by task relation."""
    if dataset == "direct":
        sheets: dict[str, list[dict]] = {}
        # Temporarily hidden:
        # sheets["Instances"] = project_columns(inst_rows, INSTANCE_COLUMNS)
        sheets["Implementations"] = project_columns(
            [row for row in inst_rows if row.get("pqc_relation") == "implements"],
            INSTANCE_COLUMNS,
        )
        # sheets["Algorithm Fixes"] = project_columns(
        #     [row for row in inst_rows if row.get("pqc_relation") == "fixes-algorithm"],
        #     INSTANCE_COLUMNS,
        # )
        return sheets
    return {"Instances": project_columns(inst_rows, INSTANCE_COLUMNS)}


def not_integrable_rows(nis: list[dict], annotations: dict, lang_map: dict) -> list[dict]:
    rows = []
    for r in nis:
        pb = r.get("pqc_bench") or {}
        rows.append({
            "instance_id": r.get("instance_id"),
            "repo": r.get("repo"),
            "pr_number": r.get("number"),
            "pr_link": r.get("prUrl"),
            "title": r.get("title"),
            "language": language_of(r, lang_map),
            "stage": pb.get("stage"),
            "reason_code": pb.get("reason_code"),
            "reason": pb.get("reason"),
        })
    return sorted(rows, key=lambda x: (x["repo"] or "", _identifier_sort_key(x["pr_number"])))


def candidate_pool_rows(annotations: dict, integrated_keys: set) -> list[dict]:
    rows = []
    for (repo, number), e in annotations.items():
        a = e.get("annotation", {})
        row = {
            "repo": repo,
            "pr_number": number,
            "pr_link": e.get("prUrl"),
            "title": e.get("title"),
            "language": e.get("prPrimaryLanguage") or e.get("primaryLanguage") or "",
            "integrated": "yes" if (repo, number) in integrated_keys else "no",
            "annotation_source": e.get("_source", ""),
        }
        row.update({col: a.get(key, "") for col, key in ANNOTATION_COLS})
        rows.append(row)
    return sorted(rows, key=lambda x: (x["language"], x["repo"] or "", _identifier_sort_key(x["pr_number"])))


# --------------------------------------------------------------------- summary
