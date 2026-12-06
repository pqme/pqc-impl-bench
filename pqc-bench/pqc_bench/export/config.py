"""Static dataset, annotation, language, and column configuration for exports."""

from __future__ import annotations

from pqc_bench.catalog import column as catalog_column

# Re-exported so importers of the export config keep one import site.
from pqc_bench.taxonomy import TEMPORARILY_DISABLED_INSTANCE_IDS  # noqa: F401


# Dataset selection and output names.
EXPORT_RESULTS_DIR = "benchmark_export_results"

DATASETS = {
    # The default source is the NIST-standardized algorithm-family implementation
    # subset. All default output names are placed under EXPORT_RESULTS_DIR.
    "direct": (
        "instances.direct_pqc.implementations.nist_standard.jsonl",
        "benchmark_export.xlsx",
    ),
    "direct-implementations": (
        "instances.direct_pqc.jsonl",
        "benchmark_export_direct_implementations.xlsx",
    ),
    "direct-fixes": (
        "instances.direct_pqc.jsonl",
        "benchmark_export_direct_fixes.xlsx",
    ),
    "surrounding": ("instances.surrounding.jsonl", "benchmark_export_surrounding.xlsx"),
    "all": ("instances.jsonl", "benchmark_export_all.xlsx"),
}

# Relation filters are applied after loading each dataset's source JSONL. The
# default `direct` input is already restricted to NIST-standard implementations.
DATASET_RELATIONS = {
    "direct-implementations": "implements",
    "direct-fixes": "fixes-algorithm",
}

# Annotation-source precedence.
# A PR can be annotated in more than one file (e.g. an early broad `random_sampling`
# pass and a later curated single-language pass). Resolve conflicts by an explicit
# precedence rather than filesystem ordering: the curated single-language files are
# authoritative, then random_sampling, then archived. Lower rank wins.
_ANNOTATION_SOURCE_RANK = {
    "rust_single_language": 0,
    "c_single_language": 0,
    "go_single_language": 0,
    "java_single_language": 0,
    "python_single_language": 0,
    "random_sampling": 1,
    "archived": 2,
}


# Language inference and per-instance corrections.
# Pascal units and programs. `.inc` is deliberately absent: liboqs and openssl
# use it for C include fragments.
_EXT_LANG = {"rs": "Rust", "c": "C", "h": "C", "cc": "C++", "cpp": "C++",
             "cxx": "C++", "py": "Python", "go": "Go", "java": "Java",
             "pas": "Pascal", "pp": "Pascal", "lpr": "Pascal",
             "dpr": "Pascal"}


# Explicit task-language corrections for mixed/generated-code PRs. These take
# precedence over repository language, GitHub's PR label, curated source lists,
# and extension counts. libcrux is authored and tested in Rust; its committed C
# and header trees are generated outputs.
_LANGUAGE_BY_INSTANCE = catalog_column("language_override")


# Annotation and workbook column schemas.
ANNOTATION_COLS = [
    ("problem_statement_sufficient", "problem_statement_sufficient_label_0_to_3"),
    ("unfair_unit_tests", "unfair_unit_tests_label_0_to_3"),
    ("other_major_issues", "other_major_issues_label_0_no_1_yes"),
    ("task_difficulty", "task_difficulty"),
    ("task_issue_type", "task_issue_type"),
    ("confidence", "confidence_1_to_5"),
    ("final_decision", "final_decision"),
    ("other_issues_explanation", "other_major_issues_explanation"),
]


# Columns exported to the Instances sheet, in order. Comment a line out to hide a
# column (the value is still computed, just not exported) and uncomment to restore.
INSTANCE_COLUMNS = [
    "instance_id",
    "repo",
    # "pr_number",
    "pr_link",
    "title",
    "language",
    "pqc_family",
    "nist_revision_status",
    "pqc_relation",
    # "base_commit",
    "parser",
    # "test_scope",
    # "flip_type",
    "grading_unit",
    "eval_targets",
    "R2_FAIL_TO_R3_PASS", "R2_NOT_RUN_TO_R3_PASS", "R2_PASS_TO_R3_PASS", "R2_FAIL_TO_R3_FAIL", "R2_PASS_TO_R3_FAIL",
    # "validated_at",
    # "annotated",
    # "annotation_source",
    "problem_statement_sufficient",
    "unfair_unit_tests",
    # "other_major_issues",
    "confidence",
    # "final_decision",
    # "other_issues_explanation",
]
