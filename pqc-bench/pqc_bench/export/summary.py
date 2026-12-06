"""The counts and distributions that head the workbook."""

from __future__ import annotations

import statistics
from collections import Counter
def summary_blocks(inst_rows: list[dict], ni_rows: list[dict], annotations: dict) -> list[tuple[str, list[tuple]]]:
    """Return (title, [(label, value), ...]) blocks for the Summary sheet."""
    n = len(inst_rows)
    repo_counts = Counter(r["repo"] for r in inst_rows if r.get("repo"))
    unique_repos = len(repo_counts)

    def dist(key):
        return sorted(Counter(r[key] for r in inst_rows).items(), key=lambda kv: (-kv[1], str(kv[0])))

    def multi_dist(key):
        # Count each value of a "|"-joined multi-value field (e.g. pqc_family), so an
        # instance touching several primitives is counted once per primitive.
        c: Counter = Counter()
        for r in inst_rows:
            for v in str(r.get(key) or "").split("|"):
                if v:
                    c[v] += 1
        return sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0])))

    blocks = [
        ("Totals", [
            ("Integrated instances", n),
            ("Unique repositories", unique_repos),
            ("Unique implementation languages", len({r["language"] for r in inst_rows if r.get("language") and r["language"] != "unknown"})),
            ("Median instances / repository", statistics.median(repo_counts.values()) if repo_counts else 0),
            ("Maximum instances / repository", max(repo_counts.values()) if repo_counts else 0),
            # Temporarily hidden:
            # ("Not integrable", len(ni_rows)),
            # ("Total evaluation targets (R2_FAIL_TO_R3_PASS + R2_NOT_RUN_TO_R3_PASS)", sum(eval_t)),
            # ("  of which strict R2_FAIL_TO_R3_PASS", sum(strict_f2p)),
            # ("  of which R2_NOT_RUN_TO_R3_PASS (compile-enabled)", sum(only_r3)),
            # ("Total R2_PASS_TO_R3_PASS tests", sum(p2p)),
            # ("Mean evaluation targets / instance", statistics.mean(eval_t)),
            # ("Mean R2_PASS_TO_R3_PASS / instance", statistics.mean(p2p)),
            # ("Max R2_PASS_TO_R3_PASS (single instance)", max(p2p)),
            # ("Instances with an annotation", len(ann_matched)),
        ]),
        ("By language", dist("language")),
        ("By repo", dist("repo")),
        ("By parser", dist("parser")),
        ("By test scope", dist("test_scope")),
        ("By PQC algorithm/family", multi_dist("pqc_family")),
        ("By PQC relation", dist("pqc_relation")),
        # Temporarily hidden:
        # ("By flip type", dist("flip_type")),
        ("By NIST revision status", dist("nist_revision_status")),
        # Temporarily hidden:
        # ("Annotation: confidence (1-5)", ann_dist("confidence")),
        # ("Annotation: problem-statement label (0-3)", ann_dist("problem_statement_sufficient")),
        # ("Annotation: unfair-tests label (0-3)", ann_dist("unfair_unit_tests")),
        # ("Not-integrable reasons", sorted(Counter(r["reason_code"] for r in ni_rows).items(),
        #                                   key=lambda kv: (-kv[1], str(kv[0])))),
    ]
    return blocks


def summary_sheets(
    inst_rows: list[dict],
    ni_rows: list[dict],
    annotations: dict,
    dataset: str,
) -> dict[str, list[tuple[str, list[tuple]]]]:
    """Build aggregate tabs, including relation summaries for direct exports."""
    if dataset == "direct":
        summaries: dict[str, list[tuple[str, list[tuple]]]] = {}
        # Temporarily hidden:
        # summaries["Summary"] = summary_blocks(inst_rows, ni_rows, annotations)
        summaries["Implementations Summary"] = summary_blocks(
            [row for row in inst_rows if row.get("pqc_relation") == "implements"],
            ni_rows,
            annotations,
        )
        # summaries["Algorithm Fixes Summary"] = summary_blocks(
        #     [row for row in inst_rows if row.get("pqc_relation") == "fixes-algorithm"],
        #     ni_rows,
        #     annotations,
        # )
        return summaries
    return {"Summary": summary_blocks(inst_rows, ni_rows, annotations)}


# ----------------------------------------------------------------------- write
