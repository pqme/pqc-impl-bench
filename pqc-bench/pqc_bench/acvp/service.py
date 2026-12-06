"""Run one implementation against one ACVP vector set, in a container.

This is deliberately independent of the R1/R2/R3 harness. It never reads
FAIL_TO_PASS or PASS_TO_PASS, never applies test_patch, and never runs the
recipe's test command or log parsers. Its only inputs are a Docker image, an
optional implementation patch, and NIST's vectors — so "the maintainer's tests
pass but NIST's vectors fail" is a result it can actually produce.

The container runs with networking disabled and only the ACVP prompt, the
driver, and any vendored driver dependencies mounted read-only. The expected
results remain host-only. The driver is copied in at run time
rather than baked into the image, so a model given the same image cannot read
it and learn which entry points are graded.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from pqc_bench.acvp import grading, vectors as vectors_mod
from pqc_bench.acvp.deps import DEPS_DIR
from pqc_bench.acvp.drivers import (
    DRIVERS_DIR,
    MISSING_GROUP_ATTRIBUTE,
    PROMPT_CONTRACT,
    STRONG,
    Driver,
)
from pqc_bench.acvp.outcomes import (
    EXIT_COMPLETED,
    MAX_RECORDED_FAILURES,
    ConformanceReport,
    RunStatus,
)

# Mount points inside the container. Fixed rather than configurable: driver
# `run` commands are written against them, and a driver that hard-codes a path
# should keep working when the harness changes on the host side.
VECTORS_MOUNT = "/acvp/vectors"
DRIVERS_MOUNT = "/acvp/drivers"
DEPS_MOUNT = "/acvp/deps"
WORK_MOUNT = "/acvp/work"
RESPONSE_NAME = "response.json"
PATCH_NAME = "implementation.patch"
PATCH_CONTEXT_RELAXED_MARKER = "patch-context-relaxed"

DEFAULT_TIMEOUT_SECONDS = 1800

# Matches run_instance.py, so a patch that applies there applies here too.
APPLY_PATCH = "git apply --whitespace=nowarn --ignore-whitespace"


def _container_script(
    driver: Driver, apply_patch: bool, relax_patch_context: bool = False
) -> str:
    """The shell script the container runs, as a single `sh -c` string."""
    prompt = f"{VECTORS_MOUNT}/{driver.algorithm}/{vectors_mod.PROMPT_FILE}"
    steps = ["cd /repo"]
    if apply_patch:
        apply = f"{APPLY_PATCH} {WORK_MOUNT}/{PATCH_NAME}"
        if relax_patch_context:
            # A hunk-level test/fix split can leave the frozen gold patch with
            # context lines that only its test patch creates. git apply is
            # atomic, so retrying without context changes nothing for a patch
            # that already applies strictly.
            apply = (
                f"{{ {apply} || {{ {APPLY_PATCH} -C0 {WORK_MOUNT}/{PATCH_NAME} "
                f"&& touch {WORK_MOUNT}/{PATCH_CONTEXT_RELAXED_MARKER}; }}; }}"
            )
        steps.append(apply)
    steps.append(f"mkdir -p $(dirname {driver.dest})")
    steps.append(f"cp {DRIVERS_MOUNT}/{driver.source} {driver.dest}")
    steps.append(f"{driver.command(prompt)} > {WORK_MOUNT}/{RESPONSE_NAME}")
    return " && ".join(steps)


def _docker_argv(
    image: str,
    work: Path,
    script: str,
    drivers_dir: Path,
    prompt_vectors_dir: Path,
    deps_dir: Path | None = None,
) -> list[str]:
    mounts = [
        "-v",
        f"{prompt_vectors_dir}:{VECTORS_MOUNT}:ro",
        "-v",
        f"{drivers_dir}:{DRIVERS_MOUNT}:ro",
    ]
    if deps_dir is not None and deps_dir.is_dir():
        # Checksummed third-party sources for drivers that cannot build from
        # the image's own cache (see pqc_bench.acvp.deps).
        mounts += ["-v", f"{deps_dir}:{DEPS_MOUNT}:ro"]
    return [
        "docker",
        "run",
        "--rm",
        # No network: the driver must compute answers, not fetch them.
        "--network", "none",
        *mounts,
        "-v",
        f"{work}:{WORK_MOUNT}",
        image,
        "sh",
        "-c",
        script,
    ]


def _stage_prompt_only(vector_set, destination: Path) -> Path:
    """Copy only prompt.json into the directory exposed to tested code.

    The complete source directory also contains expectedResults.json. It must
    stay outside the container or an evaluated patch could read the answers.
    """
    target = destination / vector_set.algorithm
    target.mkdir(parents=True)
    shutil.copyfile(
        vector_set.directory / vectors_mod.PROMPT_FILE,
        target / vectors_mod.PROMPT_FILE,
    )
    return destination


def _scope_groups(vector_set, driver: Driver) -> tuple[set[int] | None, int]:
    """Which tgIds this driver claims, and how many cases that leaves out.

    A driver may cover a subset of a vector set — circl implements ML-KEM
    encapsulation and decapsulation but not the FIPS 203 decapsulation-key
    check, and some signature implementations omit prehash or precomputed-mu
    interfaces. Grading a mode the implementation never claimed would make the
    gold patch look non-conformant and destroy calibration, so unclaimed groups
    are excluded and counted instead.

    A group is kept when every attribute named in `group_filter` holds one of
    its allowed values. MISSING_GROUP_ATTRIBUTE matches a field that is absent
    from the group; this expresses scopes that cross differently shaped group
    types without treating absence as a value NIST actually published.
    """
    if not driver.group_filter:
        return None, 0
    keep: set[int] = set()
    excluded = 0
    for group in vector_set.prompt.get("testGroups", []):
        matches = all(
            group.get(attribute, MISSING_GROUP_ATTRIBUTE) in allowed
            for attribute, allowed in driver.group_filter.items()
        )
        if matches:
            keep.add(group["tgId"])
        else:
            excluded += len(group.get("tests", []))
    return keep, excluded


def _last_meaningful_line(text: str, fallback: str) -> str:
    """Last non-blank line of a driver's stderr, as a one-line explanation.

    Drivers conventionally prefix their own message with the status name so
    raw container logs are readable on their own. The report already carries
    the status as a field, so strip that prefix here rather than rendering
    "NOT_RUN: NOT_RUN: ..." to the user.
    """
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]

    # A crash announces itself on its FIRST line ("panic: ...", "Traceback",
    # "Segmentation fault"); the last line is just a stack frame. Prefer the
    # announcement, and fall back to the last line for build errors, whose
    # useful summary comes at the end.
    for line in lines:
        lowered = line.lower()
        if lowered.startswith(("panic:", "fatal error:", "traceback", "segmentation fault")):
            return line[:300]

    for line in reversed(lines):
        stripped = line
        for status in RunStatus:
            prefix = f"{status.value}:"
            if stripped.upper().startswith(prefix):
                stripped = stripped[len(prefix):].strip()
                break
        return stripped[:300]
    return fallback


def validate(
    instance_id: str,
    repo: str,
    image: str,
    driver: Driver,
    patch: Path | None = None,
    vectors_dir: Path = vectors_mod.VECTORS_DIR,
    drivers_dir: Path = DRIVERS_DIR,
    require_strong_interface: bool = False,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    verify_digests: bool = True,
    run_id: str = "base",
    deps_dir: Path = DEPS_DIR,
    relax_patch_context: bool = False,
) -> ConformanceReport:
    """Validate `image` (optionally with `patch` applied) against one vector set.

    Set `require_strong_interface` when grading a patch you did not write. A
    strong driver uses either a base-defined contract or an explicitly enforced
    model-visible prompt contract. A weak driver names undisclosed gold-only
    symbols and is suitable only for reference-instance diagnostics.

    Set `relax_patch_context` only when an instance's driver explicitly allows
    that compatibility exception for its frozen gold patch. Strict apply is
    attempted first; evaluated patches must never enable it.
    """
    vector_set = vectors_mod.load(driver.algorithm, vectors_dir, verify_digests)
    report = ConformanceReport(
        instance_id=instance_id,
        algorithm=driver.algorithm,
        image=image,
        status=RunStatus.ERROR,
        vectors_commit=vectors_mod.commit_for(driver.algorithm, vectors_dir),
        interface_stability=driver.interface_stability,
        interface_contract=driver.interface_contract,
        interface_issue=driver.interface_issue,
        published_cases=vector_set.case_count,
        patch_sha256=(
            "sha256:" + hashlib.sha256(patch.read_bytes()).hexdigest()
            if patch is not None and patch.exists()
            else ""
        ),
        run_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        run_id=run_id,
    )

    if (
        driver.interface_contract == PROMPT_CONTRACT
        and driver.interface_issue != instance_id
    ):
        report.detail = (
            f"prompt contract is enforced for {driver.interface_issue!r}, not "
            f"the requested instance {instance_id!r}"
        )
        return report

    if require_strong_interface and driver.interface_stability != STRONG:
        report.status = RunStatus.NOT_RUN
        report.detail = (
            f"driver for {repo} is interface_stability={driver.interface_stability!r}; "
            "it has neither a base-defined nor an enforced model-visible contract, "
            "so it cannot fairly grade a patch written by someone else."
        )
        return report

    if patch is not None and not patch.exists():
        report.detail = f"patch not found: {patch}"
        return report

    if driver.unsupported_reason:
        # This is a registered, deliberately unsupported vector set rather
        # than a missing integration. Keep all of its NIST cases visible in
        # machine-readable coverage totals without launching a container that
        # cannot possibly answer them.
        report.status = RunStatus.NOT_RUN
        report.detail = driver.unsupported_reason
        report.excluded_cases = vector_set.case_count
        report.excluded_note = driver.unsupported_reason
        return report

    source = driver.source_path(drivers_dir)
    if not source.exists():
        report.detail = f"driver source not found: {source}"
        return report

    with tempfile.TemporaryDirectory(prefix="acvp-") as tmp:
        root = Path(tmp)
        work = root / "work"
        work.mkdir()
        prompt_vectors = _stage_prompt_only(vector_set, root / "prompt-vectors")
        if patch is not None:
            shutil.copy(patch, work / PATCH_NAME)

        script = _container_script(
            driver, apply_patch=patch is not None, relax_patch_context=relax_patch_context
        )
        print(f"[acvp] {instance_id} · {driver.algorithm} · {vector_set.case_count} cases")
        try:
            proc = subprocess.run(
                _docker_argv(image, work, script, drivers_dir, prompt_vectors, deps_dir),
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            report.detail = f"driver exceeded {timeout}s"
            return report
        except FileNotFoundError:
            report.detail = "docker not found on PATH"
            return report
        report.patch_context_relaxed = (
            work / PATCH_CONTEXT_RELAXED_MARKER
        ).is_file()

        # Any non-zero exit is an ERROR, whatever the code. A driver reports
        # NOT_RUN in its output instead, because a Go panic (and Python's
        # argparse) also exit 2 - see pqc_bench.acvp.outcomes.
        if proc.returncode != EXIT_COMPLETED:
            report.detail = _last_meaningful_line(
                proc.stderr, f"driver exited {proc.returncode}"
            )
            return report

        response_path = work / RESPONSE_NAME
        try:
            response = json.loads(response_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            # Exit code said success but the output is unusable: that is a
            # defect in the driver, not a statement about the implementation.
            report.detail = f"driver exited 0 but produced unusable JSON: {exc}"
            return report

    reason = grading.not_run_reason(response)
    if reason is not None:
        report.status = RunStatus.NOT_RUN
        report.detail = reason
        return report

    only_groups, excluded = _scope_groups(vector_set, driver)
    try:
        results = grading.grade(response, vector_set.expected_results, only_groups)
    except grading.ResponseFormatError as exc:
        # The driver emitted the wrong shape. That is our bug to fix, not a
        # verdict on the implementation, so it must never look like a
        # conformance failure.
        report.detail = f"driver output is not a usable ACVP response: {exc}"
        return report

    report.status = RunStatus.COMPLETED
    report.scope_filter = {k: list(v) for k, v in driver.group_filter.items()}
    report.excluded_cases = excluded
    report.excluded_note = driver.scope_note if excluded else ""
    report.total = len(results)
    report.cases = results
    report.passed = sum(1 for r in results if r.passed)
    report.failed = report.total - report.passed
    report.failures = [r for r in results if not r.passed][:MAX_RECORDED_FAILURES]

    if report.total == 0:
        # NIST published no cases for this set: grading it would report a
        # vacuous 100%, so treat an empty answer key as a harness problem.
        report.status = RunStatus.ERROR
        report.detail = f"vector set {driver.algorithm} contains no test cases"
        return report

    rate = report.conformance_rate
    scope = "" if report.full_scope else f" (of {report.published_cases} published)"
    print(
        f"[acvp] {instance_id} · {report.passed}/{report.total} passed"
        f"{scope} · {rate:.1f}%"
    )
    return report
