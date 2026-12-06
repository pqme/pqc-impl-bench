"""Opt-in individual PR-case evidence. Never promotes or edits a benchmark manifest.

Run with ``python -m pqc_bench.individual_cases --help``. Case counts are not
outcomes: only explicit terminal events can establish PASSED or FAILED.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import gzip
import json
from pathlib import Path
import re
import subprocess
import uuid

from pqc_bench.loader import load_pr_row
from pqc_bench.paths import BENCH

VERSION = 1
PHASES = ("R1", "R2", "R3")
OUTCOMES = {"PASSED", "FAILED", "SKIPPED", "ERROR", "NOT_RUN"}
EVENT_PREFIX = "PQC_CASE_EVENT "
PILOT = "cloudflare__circl-512"
CONSOLIDATED = "cloudflare__circl-470"
OVERLAY = BENCH / "experiments/individual_cases/overlays/cloudflare__circl-470.patch"
CONSOLIDATED_COMMAND = "GOTOOLCHAIN=auto go test -json -timeout 600s -run TestACVP ./kem/mlkem"
PILOT_PACKAGE = "github.com/cloudflare/circl/sign/slhdsa"
PILOT_COMMAND = "GOTOOLCHAIN=auto go test -json -timeout 1800s -run '^TestACVP$/(Keygen|Sign|Verify)/TgID_3$' ./sign/slhdsa"


def fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def text_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def read_json(path: Path) -> dict:
    with path.open() as source:
        return json.load(source)


def write_new(path: Path, value: dict) -> None:
    """Refuse to overwrite prior experimental evidence or any dataset file."""
    if path.suffix != ".json":
        raise ValueError("evidence output must use .json, not a dataset JSONL")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, ensure_ascii=False)
        output.write("\n")


def validate_catalog(catalog: dict) -> dict[str, dict]:
    if catalog.get("schema_version") != VERSION or catalog.get("scope") != "pr_individual_cases":
        raise ValueError("unsupported individual-case catalog")
    for key in ("instance_id", "base_commit", "test_patch_sha256", "adapter_revision"):
        if not isinstance(catalog.get(key), str) or not catalog[key]:
            raise ValueError(f"missing catalog {key}")
    if not re.fullmatch(r"[0-9a-f]{64}", catalog["test_patch_sha256"]):
        raise ValueError("invalid test patch fingerprint")
    cases = catalog.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("catalog must explicitly enumerate cases")
    by_id = {}
    native = set()
    for case in cases:
        for key in ("id", "parent_id", "unit", "input_fingerprint"):
            if not isinstance(case.get(key), str) or not case[key]:
                raise ValueError(f"case is missing {key}")
        if case["id"] in by_id:
            raise ValueError(f"duplicate case ID: {case['id']}")
        if case["unit"] not in {"vector", "scenario", "trial"}:
            raise ValueError("assertions and parent suites are not individual cases")
        if case.get("reproducibility") not in {"deterministic", "fixed_seed", "uncontrolled"}:
            raise ValueError("case must declare its reproducibility")
        if case["reproducibility"] == "fixed_seed" and not (
            isinstance(case.get("seed"), str) and case["seed"]
        ):
            raise ValueError("fixed-seed trials must record their seed in the catalog")
        if not re.fullmatch(r"[0-9a-f]{64}", case["input_fingerprint"]):
            raise ValueError("invalid case input fingerprint")
        if "native_id" in case:
            if not isinstance(case["native_id"], str) or "::" not in case["native_id"]:
                raise ValueError("native Go IDs must be package::test strings")
            if case["native_id"] in native:
                raise ValueError("duplicate native test mapping")
            native.add(case["native_id"])
        by_id[case["id"]] = case
    return by_id


def pilot_catalog(row: dict) -> dict:
    """Enumerate already exposed PR leaf IDs, without assigning any verdict."""
    if row["instance_id"] != PILOT:
        raise ValueError("automatic catalog discovery currently supports CIRCL-512 only")
    if row["pqc_bench"]["execution"]["test_command"] != PILOT_COMMAND:
        raise ValueError("pilot recipe changed; review the case selection")
    selected = set(row["FAIL_TO_PASS"]) | set(row["PASS_TO_PASS"])
    if row.get("pqc_bench", {}).get("grading", {}).get("mode") == "pr_individual_cases":
        selected = {PILOT_PACKAGE + "::" + case.removeprefix(row["instance_id"] + "::")
                    for case in selected}
    leaf = re.compile(re.escape(PILOT_PACKAGE) +
                      r"::TestACVP/(Keygen|Sign|Verify)/TgID_3/TcID_[0-9]+$")
    patch_hash = text_hash(row["test_patch"])
    cases = []
    for native_id in sorted(selected):
        if not leaf.fullmatch(native_id):
            if any(other.startswith(native_id + "/") for other in selected):
                continue  # parent result, not another case
            raise ValueError(f"unexpected selected leaf: {native_id}")
        key = native_id.split("::", 1)[1]
        cases.append({"id": f"{row['instance_id']}::{key}",
                      "parent_id": native_id.rsplit("/", 1)[0],
                      "native_id": native_id, "unit": "vector",
                      "reproducibility": "deterministic",
                      "input_fingerprint": fingerprint([patch_hash, native_id])})
    catalog = {"schema_version": VERSION, "scope": "pr_individual_cases",
               "instance_id": row["instance_id"], "base_commit": row["base_commit"],
               "test_patch_sha256": patch_hash, "adapter_revision": "circl512-native-go-v1",
               "selection_command": PILOT_COMMAND,
               "input_identity": "Frozen PR test patch and native group/case ID; no outcomes inferred",
               "cases": cases}
    validate_catalog(catalog)
    return catalog


def consolidated_catalog(row: dict, source_root: Path) -> dict:
    """Discover PR fixture cases from the independently hashed source inventory."""
    if row["instance_id"] != CONSOLIDATED:
        raise ValueError("unsupported consolidated adapter")
    if row["pqc_bench"]["execution"]["test_command"] != CONSOLIDATED_COMMAND:
        raise ValueError("consolidated recipe changed; review adapter")
    inventory = read_json(BENCH / "validation/test-granularity-20261110.sources.json")
    frozen = next(item for item in inventory["instances"] if item["instance_id"] == CONSOLIDATED)
    if (frozen["test_patch_sha256"] != text_hash(row["test_patch"])
            or frozen["base_commit"] != row["base_commit"]):
        raise ValueError("source audit does not match frozen instance")
    files = {item["path"]: item["sha256"] for item in frozen["extracted_source_files"]}
    used = {}
    def checked_file(path: str) -> bytes:
        data = (source_root / path).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if files.get(path) != digest:
            raise ValueError(f"source fingerprint mismatch: {path}")
        used[path] = digest
        return data
    checked_file("kem/mlkem/acvp_test.go")
    cases = []
    for operation in ("keyGen", "encapDecap"):
        prefix = f"kem/mlkem/testdata/ML-KEM-{operation}-FIPS203/"
        inputs = json.loads(gzip.decompress(checked_file(prefix + "prompt.json.gz")))
        outputs = json.loads(gzip.decompress(checked_file(prefix + "expectedResults.json.gz")))
        expected = {test["tcId"]: test for group in outputs["testGroups"] for test in group["tests"]}
        for group in inputs["testGroups"]:
            group_input = {key: value for key, value in group.items() if key != "tests"}
            for case in group["tests"]:
                test_name = f"TestACVP/{operation}/TgID_{group['tgId']}/TcID_{case['tcId']}"
                cases.append({"id": f"{CONSOLIDATED}::{test_name}",
                              "parent_id": f"github.com/cloudflare/circl/kem/mlkem::TestACVP/{operation}",
                              "native_id": f"github.com/cloudflare/circl/kem/mlkem::{test_name}",
                              "unit": "vector", "reproducibility": "deterministic",
                              "input_fingerprint": fingerprint([group_input, case, expected[case["tcId"]]])})
    catalog = {"schema_version": VERSION, "scope": "pr_individual_cases", "instance_id": CONSOLIDATED,
               "base_commit": row["base_commit"], "test_patch_sha256": text_hash(row["test_patch"]),
               "adapter_revision": "circl470-pr-loop-subtests-v1",
               "adapter_patch_sha256": hashlib.sha256(OVERLAY.read_bytes()).hexdigest(),
               "selection_command": CONSOLIDATED_COMMAND, "source_files": used,
               "cases": sorted(cases, key=lambda case: case["id"])}
    validate_catalog(catalog)
    return catalog


def make_catalog(row: dict, source_root: Path | None = None) -> dict:
    if row["instance_id"] == PILOT:
        return pilot_catalog(row)
    if source_root is None:
        raise ValueError("CIRCL-470 requires --source-root with the frozen audited PR fixtures")
    return consolidated_catalog(row, source_root)


def collect_events(catalog: dict, log: str) -> tuple[dict, list[str]]:
    """Strict start/result protocol usable by any language's PR test adapter.

    A result must follow its own start. A missing end is ERROR, not an assertion
    failure. Unstarted catalog entries are NOT_RUN, never synthesized failures.
    """
    known = validate_catalog(catalog)
    states = {}
    errors = []
    opened = closed = False
    for line_number, line in enumerate(log.splitlines(), 1):
        if not line.startswith(EVENT_PREFIX):
            continue
        try:
            event = json.loads(line[len(EVENT_PREFIX):])
            if not isinstance(event, dict):
                raise ValueError("event must be an object")
            kind = event.get("event")
            if closed:
                raise ValueError("event after run_end")
            if kind == "run_start":
                if opened or event.get("catalog_sha256") != fingerprint(catalog):
                    raise ValueError("duplicate run_start or wrong catalog fingerprint")
                opened = True
            elif not opened:
                raise ValueError("missing run_start")
            elif kind == "run_end":
                closed = True
            elif kind in {"case_start", "case_result"}:
                case_id = event.get("id")
                if case_id not in known:
                    raise ValueError(f"unknown case ID: {case_id}")
                if kind == "case_start":
                    if case_id in states:
                        raise ValueError(f"duplicate start: {case_id}")
                    states[case_id] = {"status": "STARTED"}
                else:
                    if states.get(case_id, {}).get("status") != "STARTED":
                        raise ValueError(f"result without a unique start: {case_id}")
                    if event.get("status") not in OUTCOMES - {"NOT_RUN"}:
                        raise ValueError("invalid case result")
                    states[case_id] = {"status": event["status"],
                                       "reason": str(event.get("reason", ""))}
            else:
                raise ValueError(f"unknown event: {kind}")
        except (ValueError, TypeError) as exc:
            errors.append(f"line {line_number}: {exc}")
    if not opened:
        errors.append("missing run_start")
    elif not closed:
        errors.append("missing run_end; run may be truncated")
    return finish_cases(known, states), errors


def finish_cases(known: dict, states: dict) -> dict:
    results = {}
    for case_id in known:
        result = states.get(case_id, {"status": "NOT_RUN", "reason": "no case event"})
        if result["status"] == "STARTED":
            result = {"status": "ERROR", "reason": "started without a terminal result"}
        results[case_id] = result
    return results


def collect_go(catalog: dict, log: str) -> tuple[dict, list[str]]:
    """Use only explicitly mapped Go leaf events; never expand a parent's verdict."""
    known = validate_catalog(catalog)
    mapping = {case["native_id"]: case_id for case_id, case in known.items()}
    packages = {native.split("::", 1)[0] for native in mapping}
    states = {}
    terminals = {}
    errors = []
    package_ends = set()
    for line_number, line in enumerate(log.splitlines(), 1):
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError("Go event must be an object")
        except ValueError as exc:
            errors.append(f"line {line_number}: {exc}")
            continue
        package, test, action = event.get("Package"), event.get("Test"), event.get("Action")
        if action not in {"run", "pass", "fail", "skip", "build-fail"}:
            continue
        if package not in packages:
            if test:
                errors.append(f"unexpected test package: {package}")
            continue
        if not test:
            if action in {"pass", "fail", "skip"}:
                package_ends.add(package)
            if action in {"skip", "build-fail"}:
                errors.append(f"package {package}: {action}")
            continue
        native_id = f"{package}::{test}"
        if action != "run":
            if native_id in terminals:
                errors.append(f"duplicate terminal event: {native_id}")
                continue  # retain the first verdict, especially a failure
            terminals[native_id] = action
        if native_id not in mapping:
            continue  # validate unexpected leaves and failed parents below
        case_id = mapping[native_id]
        if action == "run":
            if case_id in states:
                errors.append(f"duplicate case start: {case_id}")
            else:
                states[case_id] = {"status": "STARTED"}
        elif action in {"pass", "fail", "skip"}:
            if states.get(case_id, {}).get("status") != "STARTED":
                errors.append(f"case result without start: {case_id}")
            states[case_id] = {"status": {"pass": "PASSED", "fail": "FAILED", "skip": "SKIPPED"}[action],
                               "reason": "native Go leaf result"}
    for native_id, action in terminals.items():
        children = [name for name in terminals if name.startswith(native_id + "/")]
        if native_id not in mapping and not children:
            errors.append(f"unexpected or childless parent result: {native_id}")
        if action == "fail" and native_id not in mapping and not any(
            child in mapping and terminals[child] == "fail" for child in children
        ):
            errors.append(f"parent failed outside an observed case: {native_id}")
    if package_ends != packages:
        errors.append("missing package completion; Go log may be truncated")
    return finish_cases(known, states), errors


def phase_result(catalog: dict, phase: str, log: str, exit_code: int | None,
                 *, adapter: str = "events", stage: str = "test", timed_out: bool = False,
                 provenance: dict | None = None) -> dict:
    known = validate_catalog(catalog)
    if phase not in PHASES or stage not in {"setup", "build", "test"}:
        raise ValueError("invalid phase or execution stage")
    errors = []
    if stage != "test":
        if exit_code == 0 and not timed_out:
            raise ValueError("successful setup/build is not a completed test phase")
        cases = {key: {"status": "NOT_RUN", "reason": f"{stage} did not complete"} for key in known}
        state = "BUILD_ERROR" if stage == "build" else "SETUP_ERROR"
    else:
        if adapter not in {"events", "go"}:
            raise ValueError("unknown case adapter")
        cases, errors = (collect_go if adapter == "go" else collect_events)(catalog, log)
        statuses = {result["status"] for result in cases.values()}
        if exit_code not in {0, 1}:
            errors.append(f"test command exited {exit_code}; not an assertion verdict")
        if exit_code == 0 and "FAILED" in statuses:
            errors.append("command succeeded despite failed case events")
        if exit_code == 1 and "FAILED" not in statuses:
            errors.append("command failed without an observed failing case")
        state = "COMPLETE" if not errors and not statuses & {"ERROR", "NOT_RUN"} else "INCOMPLETE"
    if timed_out:
        state = "TIMED_OUT"
        errors.append("execution timed out")
    return {"schema_version": VERSION, "scope": "pr_individual_cases",
            "instance_id": catalog["instance_id"], "catalog_sha256": fingerprint(catalog),
            "phase": phase, "state": state, "exit_code": exit_code,
            "execution_stage": stage,
            "log_sha256": text_hash(log), "adapter": adapter,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "provenance": provenance or {}, "errors": errors,
            "counts": dict(Counter(x["status"] for x in cases.values())), "cases": cases}


def invalid_evidence_errors(result: dict) -> list[str]:
    """Separate untrustworthy verdicts from genuine execution interruptions.

    Use the persisted errors too, so historical phase files receive the same
    checks. Unknown errors fail closed; diagnostics never override bad events.
    """
    invalid = []
    for error in result["errors"]:
        if not isinstance(error, str):
            raise ValueError("phase errors must be strings")
        if error in {"execution timed out", "command failed without an observed failing case"}:
            continue
        if re.fullmatch(r"test command exited (?:None|-?\d+); not an assertion verdict", error):
            continue
        if error == "missing run_end; run may be truncated" and (
            result["state"] == "TIMED_OUT" or result.get("exit_code") not in {None, 0}
        ):
            # A validated run_start binds this interrupted stream to the catalog.
            continue
        if (result.get("adapter") == "go"
                and error == "missing package completion; Go log may be truncated"
                and (result["state"] == "TIMED_OUT" or result.get("exit_code") not in {None, 0})
                and any(case["status"] != "NOT_RUN" for case in result["cases"].values())):
            # Mapped leaf events establish that this interrupted test run began.
            continue
        if result.get("adapter") == "go" and (
            re.fullmatch(r"package .+: (?:skip|build-fail)", error)
            or error.startswith("parent failed outside an observed case: ")
            or (error.startswith("unexpected or childless parent result: ")
                and "parent failed outside an observed case: " + error.split(": ", 1)[1]
                in result["errors"])
        ):
            continue
        invalid.append(error)
    return invalid


def validate_phase(catalog: dict, result: dict) -> None:
    """Validate one phase before comparison or scoring against frozen targets."""
    known = validate_catalog(catalog)
    if (result.get("schema_version") != VERSION
            or result.get("scope") != "pr_individual_cases"
            or result.get("instance_id") != catalog["instance_id"]
            or result.get("catalog_sha256") != fingerprint(catalog)):
        raise ValueError("phase evidence belongs to a different catalog or instance")
    phase = result.get("phase")
    if phase not in PHASES:
        raise ValueError("invalid or duplicate phase")
    if set(result.get("cases", {})) != set(known):
        raise ValueError("phase result must retain every catalog case, including NOT_RUN")
    if any(case.get("status") not in OUTCOMES for case in result["cases"].values()):
        raise ValueError("invalid phase case status")
    if result.get("state") not in {"COMPLETE", "BUILD_ERROR", "SETUP_ERROR", "INCOMPLETE", "TIMED_OUT"}:
        raise ValueError("invalid execution state")
    if not isinstance(result.get("errors"), list):
        raise ValueError("phase must record protocol/execution errors")
    counts = dict(Counter(case["status"] for case in result["cases"].values()))
    if counts != result.get("counts"):
        raise ValueError("phase counts disagree with case evidence")
    if result["state"] in {"BUILD_ERROR", "SETUP_ERROR"} and (
        set(counts) != {"NOT_RUN"} or result.get("exit_code") == 0
    ):
        raise ValueError("setup/build failure cannot contain test outcomes")
    if result["state"] == "COMPLETE" and (set(counts) & {"NOT_RUN", "ERROR"} or result["errors"]):
        raise ValueError("complete phase contains incomplete/error evidence")
    invalid = invalid_evidence_errors(result)
    if invalid:
        raise ValueError(f"{phase} has invalid case evidence: {'; '.join(invalid)}")


def compare(catalog: dict, phases: list[dict]) -> dict:
    by_phase = {}
    for result in phases:
        validate_phase(catalog, result)
        phase = result["phase"]
        if phase in by_phase:
            raise ValueError("invalid or duplicate phase")
        by_phase[phase] = result
    if set(by_phase) != set(PHASES):
        raise ValueError("comparison requires R1, R2, and R3 evidence")
    from pqc_bench.report import categorize

    buckets = categorize(
        {key: value["status"] for key, value in by_phase["R2"]["cases"].items()},
        {key: value["status"] for key, value in by_phase["R3"]["cases"].items()},
    )
    diagnostic_phases = [phase for phase, result in by_phase.items()
                         if result["state"] not in {"COMPLETE", "BUILD_ERROR"} or result["errors"]]
    reasons = [f"{phase} has incomplete or error evidence" for phase in diagnostic_phases]
    if any(case["status"] == "FAILED" for case in by_phase["R3"]["cases"].values()):
        reasons.append("R3 has failing cases")
    image_ids = {result.get("provenance", {}).get("image_id") for result in phases}
    if len(image_ids) > 1:
        reasons.append("phase environments differ or image provenance is missing for some phases")
    return {"schema_version": VERSION, "scope": "pr_individual_cases",
            "instance_id": catalog["instance_id"], "catalog_sha256": fingerprint(catalog),
            "experimental": True, "integrated": False,
            "phase_fingerprints": {p: fingerprint(by_phase[p]) for p in PHASES},
            "phase_states": {p: by_phase[p]["state"] for p in PHASES},
            "diagnostic_phases": diagnostic_phases, "diagnostic_reasons": reasons,
            "counts": {key: len(ids) for key, ids in buckets.items()}, "categories": buckets,
            "grading_targets": {
                "FAIL_TO_PASS": buckets["R2_FAIL_TO_R3_PASS"] + buckets["R2_NOT_RUN_TO_R3_PASS"],
                "PASS_TO_PASS": buckets["R2_PASS_TO_R3_PASS"],
            },
            "r2_not_run_reasons": {
                key: by_phase["R2"]["cases"][key].get("reason", "")
                for key in buckets["R2_NOT_RUN_TO_R3_PASS"]
            },
            "note": "All failed-to-pass and not-run-to-pass cases count toward grading. "
                    "Phase diagnostics and reproducibility metadata do not filter targets. "
                    "No manifest targets were replaced by individual IDs."}


def command(argv: list[str], timeout: float) -> tuple[int | None, str, bool]:
    try:
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout, text=True, errors="replace")
        return proc.returncode, proc.stdout, False
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or b""
        return None, output.decode(errors="replace") if isinstance(output, bytes) else output, True


def run_pilot(row: dict, catalog: dict, output: Path, image: str, timeout: float) -> None:
    """Run three isolated containers, preserving the existing images and dataset."""
    validate_catalog(catalog)
    is_consolidated = row["instance_id"] == CONSOLIDATED
    selected_command = CONSOLIDATED_COMMAND if is_consolidated else PILOT_COMMAND
    package = "./kem/mlkem" if is_consolidated else "./sign/slhdsa"
    if (catalog["instance_id"] != row["instance_id"]
            or catalog["base_commit"] != row["base_commit"]
            or catalog["test_patch_sha256"] != text_hash(row["test_patch"])
            or catalog["selection_command"] != selected_command):
        raise ValueError("catalog differs from the frozen selected PR cases")
    if not is_consolidated and catalog != pilot_catalog(row):
        raise ValueError("pilot catalog differs from the frozen selected PR cases")
    if is_consolidated and catalog.get("adapter_patch_sha256") != hashlib.sha256(OVERLAY.read_bytes()).hexdigest():
        raise ValueError("test instrumentation overlay changed")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    output.mkdir(parents=True, exist_ok=False)
    write_new(output / "catalog.json", catalog)
    # Inspect locally: this command does not pull or publish an image.
    proc = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                          capture_output=True, text=True, check=True)
    image_id = proc.stdout.strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("could not resolve a local immutable image ID")
    results = []
    for phase in PHASES:
        container = f"pqc-individual-{uuid.uuid4().hex}"
        provenance = {"image_id": image_id, "base_commit": row["base_commit"],
                      "test_patch_sha256": text_hash(row["test_patch"]),
                      "fix_patch_sha256": text_hash(row["patch"]),
                      "selection_command": selected_command, "network": "none",
                      "adapter_patch_sha256": catalog.get("adapter_patch_sha256")}
        logs = []
        stage, code, timed_out = "setup", None, False
        try:
            subprocess.run(["docker", "create", "--name", container, "--network", "none",
                            "--entrypoint", "sleep", image_id, "infinity"],
                           check=True, capture_output=True)
            subprocess.run(["docker", "start", container], check=True, capture_output=True)
            def execute(argv: list[str]) -> tuple[int | None, str, bool]:
                outcome = command(["docker", "exec", container, *argv], timeout)
                logs.append("=== " + json.dumps(argv) + " ===\n" + outcome[1])
                return outcome
            code, head, timed_out = execute(["git", "rev-parse", "HEAD"])
            if code != 0 or head.strip() != row["base_commit"]:
                raise ValueError("container base commit does not match catalog")
            code, hashes, timed_out = execute(["sha256sum", "/tmp/test.patch", "/tmp/fix.patch"])
            actual = {line.split()[1]: line.split()[0] for line in hashes.splitlines() if len(line.split()) == 2}
            expected = {"/tmp/test.patch": text_hash(row["test_patch"]), "/tmp/fix.patch": text_hash(row["patch"])}
            if code != 0 or actual != expected:
                raise ValueError("container frozen patches do not match dataset")
            for patch in ([] if phase == "R1" else ["test"] if phase == "R2" else ["test", "fix"]):
                code, _, timed_out = execute(["git", "apply", "--whitespace=nowarn", "--ignore-whitespace", f"/tmp/{patch}.patch"])
                if code != 0:
                    break
            if code == 0 and is_consolidated and phase != "R1":
                for source_path, expected_hash in catalog["source_files"].items():
                    code, actual_hash, timed_out = execute(["sha256sum", source_path])
                    if code != 0 or actual_hash.split()[0] != expected_hash:
                        raise ValueError(f"container source differs from catalog: {source_path}")
                subprocess.run(["docker", "cp", str(OVERLAY), f"{container}:/tmp/individual-cases.patch"],
                               check=True, capture_output=True)
                code, _, timed_out = execute(["git", "apply", "--check", "/tmp/individual-cases.patch"])
                if code == 0:
                    code, _, timed_out = execute(["git", "apply", "/tmp/individual-cases.patch"])
            if code == 0:
                stage = "build"
                code, _, timed_out = execute(["env", "GOTOOLCHAIN=auto", "go", "test", "-c",
                                             "-o", "/tmp/pqc-individual.test", package])
            if code == 0:
                stage = "test"
                code, test_log, timed_out = execute(["bash", "-c", selected_command])
            else:
                test_log = ""
            raw = "\n".join(logs)
            (output / f"{phase}.log").write_text(raw)
            result = phase_result(catalog, phase, test_log, code, adapter="go", stage=stage,
                                  timed_out=timed_out, provenance=provenance)
            result["log_sha256"] = text_hash(raw)
            write_new(output / f"{phase}.json", result)
            results.append(result)
            print(f"{phase}: {result['state']} {result['counts']}", flush=True)
        finally:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)
    write_new(output / "comparison.json", compare(catalog, results))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    cat = sub.add_parser("catalog", help="enumerate selected PR cases without assigning results")
    cat.add_argument("--manifest", type=Path, default=BENCH / "instances.jsonl")
    cat.add_argument("--output", type=Path, required=True)
    cat.add_argument("--instance-id", choices=(PILOT, CONSOLIDATED), default=PILOT)
    cat.add_argument("--source-root", type=Path)
    collect = sub.add_parser("collect", help="collect explicit case results from an existing log")
    collect.add_argument("--catalog", type=Path, required=True)
    collect.add_argument("--phase", choices=PHASES, required=True)
    collect.add_argument("--log", type=Path, required=True)
    collect.add_argument("--exit-code", type=int, required=True)
    collect.add_argument("--adapter", choices=("events", "go"), default="events")
    collect.add_argument("--stage", choices=("setup", "build", "test"), default="test")
    collect.add_argument("--timed-out", action="store_true")
    collect.add_argument("--output", type=Path, required=True)
    cmp = sub.add_parser("compare", help="compare R1/R2/R3 without promoting any targets")
    cmp.add_argument("--catalog", type=Path, required=True)
    cmp.add_argument("--phases", type=Path, nargs=3, required=True)
    cmp.add_argument("--output", type=Path, required=True)
    run = sub.add_parser("pilot", help="run a supported PR case adapter in fresh local Docker containers")
    run.add_argument("--manifest", type=Path, default=BENCH / "instances.jsonl")
    run.add_argument("--instance-id", choices=(PILOT, CONSOLIDATED), default=PILOT)
    run.add_argument("--source-root", type=Path)
    run.add_argument("--image", required=True, help="existing local base image; never pulled or published")
    run.add_argument("--output", type=Path, required=True, help="new output directory")
    run.add_argument("--timeout", type=float, default=1800)
    args = parser.parse_args()
    if args.action == "catalog":
        write_new(args.output, make_catalog(load_pr_row(args.manifest, args.instance_id), args.source_root))
    elif args.action == "collect":
        write_new(args.output, phase_result(read_json(args.catalog), args.phase, args.log.read_text(),
                                          args.exit_code, adapter=args.adapter, stage=args.stage,
                                          timed_out=args.timed_out,
                                          provenance={"source": str(args.log), "execution": "imported"}))
    elif args.action == "compare":
        write_new(args.output, compare(read_json(args.catalog), [read_json(p) for p in args.phases]))
    else:
        row = load_pr_row(args.manifest, args.instance_id)
        run_pilot(row, make_catalog(row, args.source_root), args.output, args.image, args.timeout)


if __name__ == "__main__":
    main()
