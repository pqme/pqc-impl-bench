"""Categorise R2 vs R3 test outcomes and write the summary report."""

from __future__ import annotations

import json
from pathlib import Path


def normalize_transition_names(values: dict) -> dict:
    """Read legacy field aliases without mutating saved evidence.

    Historical failure buckets also included skips/errors. Nonempty ambiguous
    buckets must be rebuilt with categorize() from the original R2/R3 outcomes;
    neither IDs nor aggregate counts alone prove a strict failure transition.
    """
    result = dict(values)
    for old, new in (("FAIL_TO_PASS", "R2_FAIL_TO_R3_PASS"),
                     ("R2_NONPASS_TO_R3_PASS", "R2_FAIL_TO_R3_PASS"),
                     ("PASS_TO_PASS", "R2_PASS_TO_R3_PASS"),
                     ("FAIL_TO_FAIL", "R2_FAIL_TO_R3_FAIL"),
                     ("PASS_TO_FAIL", "R2_PASS_TO_R3_FAIL"),
                     ("ONLY_IN_R3", "R2_NOT_RUN_TO_R3_PASS")):
        if old in result:
            value = result.pop(old)
            if value and old in {
                "FAIL_TO_PASS", "R2_NONPASS_TO_R3_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL"
            }:
                raise ValueError(
                    f"Ambiguous legacy transition {old}: rebuild categories and counts "
                    "from original R2/R3 outcomes with categorize() before promotion/export"
                )
            if new in result and result[new] != value:
                raise ValueError(f"Conflicting transition fields: {old} and {new}")
            result[new] = value
    return result


def categorize(
    r2: dict[str, str],
    r3: dict[str, str],
    r1: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    """Compare observed R2/R3 outcomes; R1 does not filter grading targets.

    All failed-to-pass and not-run-to-pass cases are targets. Skips and errors
    stay distinct from assertion failures, and are not promoted as failures.
    Missing R2 results count as NOT_RUN; execution causes remain in phase logs.
    """
    fail_to_pass: list[str] = []
    pass_to_pass: list[str] = []
    fail_to_fail: list[str] = []
    pass_to_fail: list[str] = []
    only_in_r3: list[str] = []
    only_in_r3_failed: list[str] = []
    only_in_r2: list[str] = []
    skip_to_pass: list[str] = []
    error_to_pass: list[str] = []
    inconclusive: list[str] = []

    for tid in sorted(set(r2) | set(r3)):
        s2 = r2.get(tid)
        s3 = r3.get(tid)
        if s2 == "NOT_RUN":
            (only_in_r3 if s3 == "PASSED" else inconclusive).append(tid)
            continue
        if s2 is None:
            # Present in R3 but not R2. Only a test that PASSES with the fix can be
            # a fix-enabled target; one that appears but still FAILS/skips at R3
            # (e.g. the fix adds a scheme that does not compile on this toolchain)
            # is NOT a target — track it separately so it can never be promoted.
            (only_in_r3 if s3 == "PASSED" else only_in_r3_failed).append(tid)
            continue
        if s3 is None:
            only_in_r2.append(tid)
            continue
        transition = (s2, s3)
        if transition == ("FAILED", "PASSED"):
            fail_to_pass.append(tid)
        elif transition == ("PASSED", "PASSED"):
            pass_to_pass.append(tid)
        elif transition == ("FAILED", "FAILED"):
            fail_to_fail.append(tid)
        elif transition == ("PASSED", "FAILED"):
            pass_to_fail.append(tid)
        elif transition == ("SKIPPED", "PASSED"):
            skip_to_pass.append(tid)
        elif transition == ("ERROR", "PASSED"):
            error_to_pass.append(tid)
        else:
            inconclusive.append(tid)
    return {
        "R2_FAIL_TO_R3_PASS": fail_to_pass,
        "R2_PASS_TO_R3_PASS": pass_to_pass,
        "R2_FAIL_TO_R3_FAIL": fail_to_fail,
        "R2_PASS_TO_R3_FAIL": pass_to_fail,
        "R2_NOT_RUN_TO_R3_PASS": only_in_r3,
        "ONLY_IN_R3_FAILED": only_in_r3_failed,
        "ONLY_IN_R2": only_in_r2,
        "R2_SKIP_TO_R3_PASS": skip_to_pass,
        "R2_ERROR_TO_R3_PASS": error_to_pass,
        "INCONCLUSIVE": inconclusive,
    }


def not_run_to_pass_targets(cats: dict[str, list[str]]) -> list[str]:
    """Every observed NOT_RUN-to-PASSED transition counts toward grading."""
    return list(cats["R2_NOT_RUN_TO_R3_PASS"])


def validate(
    r1: dict[str, str] | None,
    r2: dict[str, str],
    r3: dict[str, str],
    cats: dict[str, list[str]],
) -> tuple[bool, str, str]:
    """Decide whether this instance is a usable benchmark task (gold-patch gates).

    Returns ``(valid, error_msg, remark)``. Mirrors mobiledev-bench's
    `Report.check`: an instance is valid only if the gold (fix) patch makes at
    least one test green that isn't green without it, with no regressions. Two
    ways a test can be "green only with the fix":
      * R2_FAIL_TO_R3_PASS — it has a reported FAILED status in R2 and passes in R3, or
      * R2_NOT_RUN_TO_R3_PASS   — it doesn't even run in R2 (e.g. base+test_patch fails to
        compile because the test calls an API the fix adds) but passes in R3.
        This is mobiledev-bench's "none→pass"; we accept it but flag it with a
        `remark`, since non-execution is not an observed assertion failure.

    The base run R1 (`r1`) sharpens the anomaly check; pass None when skipped.
    """
    # 1. The fix phase must produce test results at all. Zero tests means the
    #    suite never ran — e.g. base+test+fix didn't compile (the cargo/cmake
    #    build-failure signal). Without R3 results nothing can be concluded.
    if not r3:
        return False, "no tests ran after applying the fix patch (build/run failure?)", ""

    # 2. The fix must not regress anything that passed with the test patch alone.
    regressions = sorted(tid for tid in r2 if r2[tid] == "PASSED"
                         and tid in r3 and r3[tid] != "PASSED")
    if regressions:
        sample = ", ".join(regressions[:5])
        return False, f"fix patch regressed {len(regressions)} passing test(s): {sample}", ""

    # Both transitions count, without a base-status or eligibility filter.
    enabled = not_run_to_pass_targets(cats)
    if not cats["R2_FAIL_TO_R3_PASS"] and not enabled:
        return False, "no R2_FAIL_TO_R3_PASS / R2_NOT_RUN_TO_R3_PASS targets", ""

    # 4. Anomaly (needs R1): a test that passed at base, is absent or skipped
    #    with the test patch, yet fails with the fix — the test/fix interaction
    #    is inconsistent, so the instance can't be trusted.
    if r1 is not None:
        for tid in sorted(set(r2) | set(r3)):
            r2s = r2.get(tid)
            if r3.get(tid) == "FAILED" and r2s in (None, "SKIPPED") and r1.get(tid) == "PASSED":
                return False, f"anomalous test {tid!r}: passed at base, {r2s or 'absent'} with test_patch, fails with fix", ""

    remark = ""
    if not cats["R2_FAIL_TO_R3_PASS"] and enabled:
        remark = (
            f"fix-enabled instance: base+test_patch produced no runnable result for these tests "
            f"(R2 has {len(r2)} tests vs R3 {len(r3)} — the target was unavailable "
            f"or execution stopped before the test ran). The {len(enabled)} "
            f"fix-enabled tests appear only with the fix and are the evaluation "
            f"targets."
        )
    return True, "", remark


def validate_broad(
    r1: dict[str, str] | None,
    r2: dict[str, str],
    r3: dict[str, str],
    cats: dict[str, list[str]],
) -> tuple[bool, str, str]:
    """Validate an additional broad regression run.

    Unlike the focused benchmark run, a broad suite does not need to discover a
    second FAIL_TO_PASS grading target: its purpose is to check that the gold patch still
    runs the wider suite without regressing or hiding tests. The focused run is
    independently responsible for proving that the implementation fixes/enables
    at least one evaluation target.
    """
    if not r3:
        return False, "no broad tests ran after applying the fix patch (build/run failure?)", ""
    regressions = sorted(tid for tid in r2 if r2[tid] == "PASSED"
                         and tid in r3 and r3[tid] != "PASSED")
    if regressions:
        sample = ", ".join(regressions[:5])
        return False, (
            f"fix patch regressed {len(regressions)} broad passing test(s): {sample}"
        ), ""
    if cats.get("ONLY_IN_R3_FAILED"):
        sample = ", ".join(cats["ONLY_IN_R3_FAILED"][:5])
        return False, (
            f"{len(cats['ONLY_IN_R3_FAILED'])} broad test(s) appeared only with the fix "
            f"but did not pass: {sample}"
        ), ""
    if cats["ONLY_IN_R2"]:
        sample = ", ".join(cats["ONLY_IN_R2"][:5])
        return False, (
            f"fix patch caused {len(cats['ONLY_IN_R2'])} broad test(s) to disappear: {sample}"
        ), ""
    return True, "", (
        "broad regression suite passed; focused benchmark validity is evaluated separately"
    )


def write_report(
    row: dict,
    r1: dict[str, str] | None,
    r2: dict[str, str],
    r3: dict[str, str],
    cats: dict[str, list[str]],
    valid: bool,
    error_msg: str,
    workdir: Path,
    remark: str = "",
) -> dict:
    report_path = workdir / "report.json"
    summary = {
        "instance_id": row.get("instance_id"),
        "repo": row["repo"],
        "number": row["number"],
        "base_commit": row["base_commit"],
        "valid": valid,
        "error_msg": error_msg,
        "remark": remark,
        "r1_count": None if r1 is None else len(r1),
        "r2_count": len(r2),
        "r3_count": len(r3),
        "counts": {k: len(v) for k, v in cats.items()},
        "categories": cats,
        "scraper_FAIL_TO_PASS": row.get("FAIL_TO_PASS", []),
        "scraper_PASS_TO_PASS": row.get("PASS_TO_PASS", []),
    }
    report_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
