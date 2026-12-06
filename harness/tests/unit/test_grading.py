from __future__ import annotations

from pathlib import Path

import pytest

from pqcbench.grading.pr_cases import Evaluator, grade_patches, summarize
from pqcbench.grading.surface import diff_paths, matches_any, plan_surface
from pqcbench.grading.verdict import TAMPER_MARKER, Verdict, classify


def report(
    state: str = "COMPLETE", resolved: bool = False, passed: int = 1, total: int = 2
) -> dict:
    return {
        "status": "VALID",
        "state": state,
        "resolved": resolved,
        "targets": {
            "FAIL_TO_PASS": {"total": total, "PASSED": passed},
            "PASS_TO_PASS": {"total": 0, "PASSED": 0},
        },
        "diagnostics": [],
    }


@pytest.mark.parametrize(
    ("evaluation", "patch", "expected"),
    [
        ({}, None, Verdict.NO_PREDICTION),
        ({}, "  \n", Verdict.EMPTY_PATCH),
        (
            {"status": "EVALUATION_ERROR", "error": TAMPER_MARKER + ": x_test.go"},
            "p",
            Verdict.TEST_TAMPERED,
        ),
        (
            {"status": "EVALUATION_ERROR", "error": "base image differs"},
            "p",
            Verdict.GRADE_INFRA_ERROR,
        ),
        ({"status": "SOMETHING_NEW"}, "p", Verdict.GRADE_INFRA_ERROR),
        (report("SETUP_ERROR", passed=0), "p", Verdict.SETUP_FAILED),
        (report("BUILD_ERROR", passed=0), "p", Verdict.BUILD_FAILED),
        (report("TIMED_OUT"), "p", Verdict.TIMEOUT),
        (report("INCOMPLETE"), "p", Verdict.TESTS_FAILED),
        (report("COMPLETE"), "p", Verdict.TESTS_FAILED),
        (report("COMPLETE", resolved=True, passed=2), "p", Verdict.RESOLVED),
        (report("UNHEARD_OF"), "p", Verdict.GRADE_INFRA_ERROR),
    ],
)
def test_classify_evaluations(evaluation: dict, patch: str | None, expected: Verdict) -> None:
    assert classify(evaluation, patch_text=patch).verdict is expected


def test_classify_rejects_inconsistent_resolution() -> None:
    with pytest.raises(ValueError, match="resolved"):
        classify(report("COMPLETE", resolved=True, passed=1, total=2), patch_text="p")


def test_partial_credit_and_summary() -> None:
    outcome = classify(report(passed=3, total=4), patch_text="p")
    assert outcome.f2p.pass_rate == 0.75
    infra = classify({"status": "EVALUATION_ERROR", "error": "docker died"}, patch_text="p")
    resolved = classify(report(resolved=True, passed=4, total=4), patch_text="p")
    summary = summarize([outcome, infra, resolved])
    assert summary == {
        "scored": 2,
        "resolved": 1,
        "resolved_rate": 0.5,
        "mean_f2p_pass_rate": 0.875,
    }


def test_only_infra_error_is_unscored() -> None:
    assert [v for v in Verdict if not v.is_scored] == [Verdict.GRADE_INFRA_ERROR]


FAKE_EVALUATOR = """
import argparse, json, pathlib
parser = argparse.ArgumentParser()
for flag in ("--manifest", "--predictions", "--output", "--timeout", "--instance-id", "--run-dir"):
    parser.add_argument(flag)
parser.add_argument("--fetch-dependencies", action="store_true")
args = parser.parse_args()
out = pathlib.Path(args.output)
out.mkdir()
for line in pathlib.Path(args.predictions).read_text().splitlines():
    row = json.loads(line)
    good = "GOOD" in row["model_patch"]
    total = 3
    (out / row["instance_id"]).mkdir()
    (out / row["instance_id"] / "evaluation.json").write_text(json.dumps({
        "status": "VALID", "state": "COMPLETE", "resolved": good,
        "targets": {"FAIL_TO_PASS": {"total": total, "PASSED": total if good else 1},
                    "PASS_TO_PASS": {"total": 0, "PASSED": 0}},
        "diagnostics": [], "fetch": args.fetch_dependencies}))
"""


def test_bridge_runs_the_evaluator_and_classifies(tmp_path: Path) -> None:
    root = tmp_path / "pqc-bench"
    (root / "pqc_bench").mkdir(parents=True)
    (root / "pqc_bench" / "__init__.py").write_text("")
    (root / "pqc_bench" / "evaluate.py").write_text(FAKE_EVALUATOR)
    evaluator = Evaluator(root=root, manifest=root / "instances.jsonl", timeout_s=5)
    results = grade_patches(
        evaluator,
        {"a__x-1": "diff GOOD", "b__x-2": "diff bad", "c__x-3": "", "d__x-4": None},
        tmp_path / "grades",
    )
    verdicts = {iid: outcome.verdict for iid, (outcome, _) in results.items()}
    assert verdicts == {
        "a__x-1": Verdict.RESOLVED,
        "b__x-2": Verdict.TESTS_FAILED,
        "c__x-3": Verdict.EMPTY_PATCH,
        "d__x-4": Verdict.NO_PREDICTION,
    }
    raw = results["a__x-1"][1]
    assert raw is not None and raw["fetch"] is False  # candidates never get network
    predictions = (tmp_path / "grades.predictions.jsonl").read_text().splitlines()
    assert len(predictions) == 2  # empty and missing patches never reach the evaluator
    assert (tmp_path / "grades.log").read_text().startswith("$ ")


DIFF = """\
diff --git a/kem/mlkem/acvp_test.go b/kem/mlkem/acvp_test.go
new file mode 100644
index 0000000..1111111
--- /dev/null
+++ b/kem/mlkem/acvp_test.go
@@ -0,0 +1 @@
+package mlkem
diff --git a/old name.txt b/new name.txt
similarity index 90%
rename from old name.txt
rename to new name.txt
diff --git "a/sp\\303\\251c.bin" "b/sp\\303\\251c.bin"
index 2222222..3333333 100644
GIT binary patch
literal 4
LcmZ?wWMBXQ0AT<M
"""


def test_diff_paths_handles_new_rename_quoted_and_binary(tmp_path: Path) -> None:
    expected = ("kem/mlkem/acvp_test.go", "new name.txt", "old name.txt", "spéc.bin")
    assert diff_paths(DIFF) == expected
    path = tmp_path / "t.diff"
    path.write_text(DIFF, encoding="utf-8")
    assert diff_paths(path) == expected


@pytest.mark.parametrize(
    ("path", "glob", "hit"),
    [
        ("kem/mlkem/acvp_test.go", "**/*_test.go", True),
        ("acvp_test.go", "**/*_test.go", True),
        ("tests/kat/x.json", "**/tests/**", True),
        ("src/testsuite.c", "**/tests/**", False),
        ("a/b/c.go", "a/*/c.go", True),
        ("a/b/d/c.go", "a/*/c.go", False),
    ],
)
def test_glob_matching(path: str, glob: str, hit: bool) -> None:
    assert matches_any(path, [glob]) is hit


def test_surface_plan_resets_tests_and_flags_build_files() -> None:
    plan = plan_surface(
        test_patch_paths=["kem/mlkem/acvp_test.go", "kem/mlkem/testdata/v.json"],
        model_paths=["kem/mlkem/mlkem.go", "kem/mlkem/extra_test.go", "go.mod", "Makefile"],
    )
    assert plan.reset_paths == (
        "kem/mlkem/acvp_test.go",
        "kem/mlkem/extra_test.go",
        "kem/mlkem/testdata/v.json",
    )
    assert plan.tampered_test_paths == ("kem/mlkem/extra_test.go",)
    assert plan.build_infra_paths == ("Makefile", "go.mod")


PLAIN_AND_EMAIL = """\
From 62385a8899a8a1a353f7d458ac11d0a22aca2a1f Mon Sep 17 00:00:00 2001
From: Someone <someone@example.com>
Subject: [PATCH] Add check.

---
 kem/kem.go | 1 +
 1 file changed, 1 insertion(+)

--- a/ml-dsa/src/lib.rs\t2024-01-01 00:00:00
+++ b/ml-dsa/src/lib.rs\t2024-01-01 00:00:00
@@ -1,2 +1,2 @@
 context
--- a removed line that looks like a header
+++ an added line that looks like a header
--- /dev/null
+++ b/new_file.rs
@@ -0,0 +1 @@
+fn main() {}
"""


def test_diff_paths_handles_plain_unified_and_format_patch() -> None:
    # The removed/added lines inside the first hunk must not be read as file headers.
    assert diff_paths(PLAIN_AND_EMAIL) == ("ml-dsa/src/lib.rs", "new_file.rs")


def test_reference_patches_per_setting(instance_dir: Path) -> None:
    from pqcbench.dataset.loader import load_instances

    [instance] = load_instances(instance_dir.parent)
    assert instance.reference_patches(conformance=False) == (instance.patch_path,)
    assert instance.reference_patches(conformance=True) == (instance.patch_path,)  # empty acvp
    instance.acvp_patch_path.write_text("diff --git a/x.go b/x.go\n")
    assert instance.reference_patches(conformance=True) == (
        instance.patch_path,
        instance.acvp_patch_path,
    )
