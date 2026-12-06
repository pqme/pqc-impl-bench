"""Group observed PR-vector outcomes without changing benchmark grading.

Reports support source-bound catalogs for all workshop instances and retain every verdict,
NIST group metadata, source fingerprints, and the original execution provenance.
"""

from __future__ import annotations

import argparse
from collections import Counter
import gzip
import hashlib
import json
import re
from pathlib import Path

from pqc_bench.individual_cases import (
    CONSOLIDATED,
    fingerprint,
    phase_result,
    read_json,
    text_hash,
    validate_catalog,
)

STATUSES = ("PASSED", "FAILED", "SKIPPED", "ERROR", "NOT_RUN")


def fixture_groups(catalog: dict, source_root: Path) -> dict:
    """Join exact frozen PR inputs to cases; never use the separate ACVP corpus."""
    known = validate_catalog(catalog)
    if catalog["instance_id"] != CONSOLIDATED:
        raise ValueError("fixture grouping currently supports CIRCL-470 only")
    mapping = {}
    for mode in ("keyGen", "encapDecap"):
        fixture = f"ML-KEM-{mode}-FIPS203"
        files = {}
        for name in ("prompt", "expectedResults"):
            relative = f"kem/mlkem/testdata/{fixture}/{name}.json.gz"
            data = (source_root / relative).read_bytes()
            if hashlib.sha256(data).hexdigest() != catalog["source_files"].get(
                relative
            ):
                raise ValueError(f"fixture fingerprint mismatch: {relative}")
            files[name] = json.loads(gzip.decompress(data))
        prompt = files["prompt"]
        if (prompt["algorithm"], prompt["mode"], prompt["revision"]) != (
            "ML-KEM",
            mode,
            "FIPS203",
        ):
            raise ValueError("unexpected fixture identity")
        expected = {
            case["tcId"]: case
            for group in files["expectedResults"]["testGroups"]
            for case in group["tests"]
        }
        for group in prompt["testGroups"]:
            metadata = {k: v for k, v in group.items() if k != "tests"}
            operation = metadata.get("function", mode)
            for case in group["tests"]:
                case_id = f"{CONSOLIDATED}::TestACVP/{mode}/TgID_{group['tgId']}/TcID_{case['tcId']}"
                if case_id in mapping or case_id not in known:
                    raise ValueError("duplicate or unselected fixture case")
                if (
                    fingerprint([metadata, case, expected[case["tcId"]]])
                    != known[case_id]["input_fingerprint"]
                ):
                    raise ValueError(f"case fingerprint mismatch: {case_id}")
                mapping[case_id] = {
                    "fixture": fixture,
                    "algorithm": prompt["algorithm"],
                    "mode": mode,
                    "revision": prompt["revision"],
                    "operation": operation,
                    "group": metadata,
                    "tcId": case["tcId"],
                }
    if set(mapping) != set(known):
        raise ValueError("fixture grouping does not cover exactly the selected cases")
    return mapping


def catalog_groups(catalog: dict) -> dict:
    """Metadata is part of the hashed catalog, including non-vector scenarios."""
    known = validate_catalog(catalog)
    fields = (
        "fixture",
        "algorithm",
        "mode",
        "revision",
        "operation",
        "group",
        "tcId",
        "record",
        "case_parameters",
    )
    mapping = {}
    for case_id, case in known.items():
        if not case.get("operation"):
            raise ValueError(
                "catalog lacks operation metadata; use the legacy fixture adapter"
            )
        mapping[case_id] = {key: case[key] for key in fields if key in case}
        mapping[case_id]["group"] = {
            k: v
            for k, v in case.get("group", {}).items()
            if k not in {"pk", "sk", "dk", "ek"}
        }
        parent = case["parent_id"]
        if catalog["instance_id"].startswith("openjdk"):
            parent = parent.removeprefix("test/jdk/")
        elif catalog["instance_id"].startswith("openssl"):
            parent = {
                "test_ml_dsa": "30-test_ml_dsa.t",
                "test_internal_ml_kem": "03-test_internal_ml_kem.t",
                "test_evp_extra_ml_kem": "03-test_evp_extra_ml_kem.t",
            }[parent]
        elif catalog["instance_id"].startswith("randombit"):
            operation = case["operation"]
            suffix = {
                "roundtrip": "PQC KAT for ML-KEM",
                "keyGen": "PQC ACVP KAT for ML-KEM KeyGen",
                "encapsulation": "PQC ACVP KAT for ML-KEM Encap",
            }[operation]
            parent += (
                "::" + suffix + " with parameters " + case["group"]["parameterSet"]
            )
        mapping[case_id]["native_parent_id"] = parent
    return mapping


def framework_skips(log: str) -> list[dict]:
    """Keep explicit skips of selected OpenSSL executable invocations separate."""
    selected = {
        "30-test_ml_dsa.t",
        "03-test_internal_ml_kem.t",
        "03-test_evp_extra_ml_kem.t",
    }
    current = None
    skipped = []
    for line in log.splitlines():
        header = re.match(r"^(\d+-[\w-]+\.t) \.+\s*(.*)$", line)
        if header:
            current = header[1] if header[1] in selected else None
            if current and header[2].startswith("skipped:"):
                skipped.append(
                    dict(
                        id=current,
                        unit="recipe",
                        status="SKIPPED",
                        reason=header[2][8:].strip(),
                    )
                )
        event = re.match(r"^ok (\d+).*#\s*skip\s+(.*)$", line, re.I)
        if current and event:
            skipped.append(
                dict(
                    id=current + "::TAP_" + event[1],
                    unit="executable_invocation",
                    status="SKIPPED",
                    reason=event[2],
                )
            )
    return skipped


def summarize(catalog: dict, result: dict, log: str, mapping: dict, label: str) -> dict:
    known = validate_catalog(catalog)
    if (
        result["catalog_sha256"] != fingerprint(catalog)
        or result["instance_id"] != catalog["instance_id"]
    ):
        raise ValueError("result belongs to a different catalog")
    if result["log_sha256"] != text_hash(log):
        raise ValueError("result log fingerprint mismatch")
    if set(result["cases"]) != set(known) or set(mapping) != set(known):
        raise ValueError("grouping and results must cover exactly the catalog")
    stage = result.get("execution_stage", {
        "BUILD_ERROR": "build", "SETUP_ERROR": "setup"
    }.get(result["state"], "test"))
    replay = phase_result(
        catalog,
        result["phase"],
        log,
        result["exit_code"],
        adapter=result["adapter"],
        stage=stage,
        timed_out=result["state"] == "TIMED_OUT",
    )
    for key in ("cases", "counts", "state", "errors"):
        if replay[key] != result[key]:
            raise ValueError(f"result differs from observed log: {key}")
    totals = Counter()
    operations = {}
    groups = {}
    cases = []
    failed_native = {
        known[key]["native_id"]: key
        for key, value in result["cases"].items()
        if value["status"] == "FAILED" and "native_id" in known[key]
    }
    output = {key: [] for key in failed_native.values()}
    for line in log.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        native = f"{event.get('Package')}::{event.get('Test')}"
        if event.get("Action") == "output" and native in failed_native:
            output[failed_native[native]].append(event.get("Output", ""))
    for case_id, info in sorted(
        mapping.items(),
        key=lambda item: (
            item[1].get("mode", item[1]["operation"]),
            item[1].get("group", {}).get("tgId", 0),
            item[1].get("tcId", 0),
            item[0],
        ),
    ):
        verdict = result["cases"][case_id]
        status = verdict["status"]
        totals[status] += 1
        operation_key = (info["algorithm"], info["operation"])
        operations.setdefault(operation_key, Counter())[status] += 1
        group_key = (
            info.get("fixture"),
            info["operation"],
            fingerprint(info.get("group", {})),
        )
        group = groups.setdefault(
            group_key,
            {
                "fixture": info.get("fixture"),
                "algorithm": info.get("algorithm"),
                "mode": info.get("mode", info["operation"]),
                "operation": info["operation"],
                **info["group"],
                "counts": Counter(),
            },
        )
        group["counts"][status] += 1
        cases.append(
            {
                "id": case_id,
                "parent_id": known[case_id]["parent_id"],
                "input_fingerprint": known[case_id]["input_fingerprint"],
                **(
                    {
                        "unit": known[case_id]["unit"],
                        "reproducibility": known[case_id]["reproducibility"],
                    }
                    if "operation" in known[case_id]
                    else {}
                ),
                **info,
                **verdict,
                "failure_output": "".join(output.get(case_id, [])),
            }
        )

    def counts(counter: Counter) -> dict:
        return {"total": sum(counter.values()), **{s: counter[s] for s in STATUSES}}

    return {
        "schema_version": 1,
        "scope": "pr_individual_cases",
        "label": label,
        "instance_id": catalog["instance_id"],
        "phase": result["phase"],
        "state": result["state"],
        "exit_code": result["exit_code"],
        "recorded_at": result["recorded_at"],
        "provenance": result["provenance"],
        "catalog_sha256": fingerprint(catalog),
        "result_sha256": fingerprint(result),
        "log_sha256": text_hash(log),
        "fixture_sources": {
            path: digest
            for path, digest in catalog["source_files"].items()
            if path.endswith((".json.gz", ".json.zip", ".json", ".vec", ".txt", ".rsp"))
        },
        "grouping_sha256": fingerprint(mapping),
        "errors": result["errors"],
        "counts": counts(totals),
        "operations": [
            {"algorithm": alg, "operation": op, "counts": counts(counter)}
            for (alg, op), counter in sorted(operations.items())
        ],
        **(
            {
                "framework_skips": framework_skips(log),
                "process_exit_code": result["provenance"].get(
                    "command_exit_code", result["exit_code"]
                ),
                "diagnostic_output_tail": "\n".join(
                    [
                        line
                        for line in log.splitlines()
                        if not line.startswith(("PQC_CASE_EVENT ", "{"))
                    ][-30:]
                ),
            }
            if all("operation" in c for c in known.values())
            else {}
        ),
        "groups": [
            {**group, "counts": counts(group["counts"])} for group in groups.values()
        ],
        "cases": cases,
        **(
            {
                "units": {
                    unit: counts(
                        Counter(c["status"] for c in cases if c["unit"] == unit)
                    )
                    for unit in sorted({c["unit"] for c in cases})
                }
            }
            if all("unit" in c for c in cases)
            else {}
        ),
        "note": (
            "Selected PR cases only. Units distinguish vectors, scenarios, and trials; uncontrolled trials are diagnostic. "
            if all("operation" in c for c in known.values())
            else "Selected PR vectors only. "
        )
        + "Parent results are not additional cases. "
        "COMPLETE means all case outcomes were observed, not that all passed. "
        "This report does not change grading targets or establish F2P transitions.",
    }


def markdown(report: dict) -> str:
    lines = [
        f"# {report['label']}",
        "",
        f"Instance: `{report['instance_id']}`. "
        f"Recorded execution: `{report['recorded_at']}`. State: **{report['state']}**.",
        "",
        report["note"],
        "",
        "Execution provenance:",
        "",
        "```json",
        json.dumps(report["provenance"], indent=2),
        "```",
        "",
        "| Operation | Total | Passed | Failed | Skipped | Error | Not run |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    def values(c: dict) -> str:
        return " | ".join(str(c[key]) for key in ("total", *STATUSES))

    for op in report["operations"]:
        lines.append(f"| {op['operation']} | {values(op['counts'])} |")
    lines += [
        f"| **Total** | {values(report['counts'])} |",
        "",
        "## Vector groups",
        "",
        "| Mode | Operation | Parameter set | tgId | Total | Passed | Failed | Skipped | Error | Not run |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in report["groups"]:
        lines.append(
            f"| {group['mode']} | {group['operation']} | {group.get('parameterSet', '—')} | "
            f"{group.get('tgId', '—')} | {values(group['counts'])} |"
        )
    if report.get("framework_skips"):
        lines += ["", "## Framework skips (outside individual case totals)", ""]
        for skip in report["framework_skips"]:
            lines.append(f"- `{skip['id']}`: {skip['reason']}")
    lines += ["", "## Failures", ""]
    failed = [case for case in report["cases"] if case["status"] == "FAILED"]
    for case in failed:
        lines += [
            f"### `{case['id']}`",
            "",
            "```text",
            case["failure_output"].rstrip(),
            "```",
            "",
        ]
    if not failed:
        lines += ["No observed failed cases.", ""]
    lines += [
        "## Individual cases",
        "",
        "| Case ID | Operation | Parameter set | Status |",
        "| --- | --- | --- | --- |",
    ]
    for case in report["cases"]:
        lines.append(
            f"| `{case['id']}` | {case['operation']} | "
            f"{case['group'].get('parameterSet', '—')} | {case['status']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "result", "log", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument(
        "--source-root",
        type=Path,
        help="required only for legacy catalogs without metadata",
    )
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    catalog = read_json(args.catalog)
    report = summarize(
        catalog,
        read_json(args.result),
        args.log.read_text(),
        catalog_groups(catalog)
        if all("operation" in c for c in catalog["cases"])
        else fixture_groups(catalog, args.source_root),
        args.label,
    )
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output_dir / "report.md").write_text(markdown(report))
    print(json.dumps(report["counts"]))


if __name__ == "__main__":
    main()
