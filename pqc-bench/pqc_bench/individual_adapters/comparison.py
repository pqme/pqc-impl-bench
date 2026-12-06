"""Replay source-bound phase evidence and report individual F2P transitions."""

import argparse
from collections import Counter
from pathlib import Path

from pqc_bench.individual_cases import (
    PHASES,
    compare,
    fingerprint,
    read_json,
    write_new,
)
from pqc_bench.individual_case_report import catalog_groups, summarize


def comparison(directory: Path):
    catalog = read_json(directory / "catalog.json")
    if catalog.get("validation_control"):
        raise ValueError(
            "deliberate failure controls cannot establish benchmark targets"
        )
    phases = [read_json(directory / f"{phase}.json") for phase in PHASES]
    mapping = catalog_groups(catalog)
    for phase in phases:
        summarize(
            catalog,
            phase,
            (directory / f"{phase['phase']}.log").read_text(),
            mapping,
            "validation",
        )
    report = compare(catalog, phases)
    categories = {
        case_id: category
        for category, ids in report["categories"].items()
        for case_id in ids
    }
    report["cases"] = [
        {
            **case,
            **mapping[case["id"]],
            "category": categories[case["id"]],
            "phases": {p["phase"]: p["cases"][case["id"]] for p in phases},
        }
        for case in catalog["cases"]
    ]
    grouped = {}
    for case in report["cases"]:
        key = (
            case.get("algorithm"),
            case.get("operation"),
            case["unit"],
            fingerprint(case.get("group", {})),
        )
        group = grouped.setdefault(
            key,
            dict(
                algorithm=key[0],
                operation=key[1],
                unit=key[2],
                group=case.get("group", {}),
                counts=Counter(),
            ),
        )
        group["counts"][case["category"]] += 1
    report["groups"] = list(grouped.values())
    report["phase_counts"] = {phase["phase"]: phase["counts"] for phase in phases}
    report["grading_targets_changed"] = False
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    report = comparison(args.run_dir)
    write_new(args.output, report)
    print(report["counts"])


if __name__ == "__main__":
    main()
