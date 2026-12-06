"""Validate or grade the isolated two-task manifest using the existing runners."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1]
sys.path.insert(0, str(BENCH))
from pqc_bench.individual_adapters.run import run
from pqc_bench.individual_adapters.comparison import comparison
from pqc_bench.individual_adapters.grading import TRANSITIONS, load_reference
from pqc_bench.individual_cases import fingerprint, text_hash
from pqc_bench.acvp.candidate import Profile, grade_candidate, gold_plus_acvp_patches


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def profile(row):
    # Regenerate historical error metadata and cap resources; preserve EVP calls.
    def build_setup(source):
        anchor = 'make -j"$(nproc)"'
        if source.count(anchor) != 1:
            raise ValueError("OpenSSL driver build anchor changed")
        return source.replace(anchor, "make errors 1>&2\nmake -j4")

    def cap(_):
        return {"openssl/openssl/pqc_acvp.sh": build_setup}, {}

    family = row["pqc_bench"]["algorithm_family"]
    return Profile(
        row["instance_id"],
        row["repo"],
        (family,),
        615 if family == "ML-DSA" else 435,
        recipe=cap,
    )


def reference(row, directory, archive, digest):
    report = comparison(directory)
    phase = json.loads((directory / "R3.json").read_text())
    catalog = json.loads((directory / "catalog.json").read_text())
    if (
        phase["state"] != "COMPLETE"
        or phase["counts"] != {"PASSED": len(catalog["cases"])}
        or phase["errors"]
    ):
        raise ValueError(f"Incomplete gold reference: {row['instance_id']}")
    ref = {
        "schema_version": 1,
        "scope": "pr_individual_cases",
        "instance_id": row["instance_id"],
        "base_commit": row["base_commit"],
        "test_patch_sha256": text_hash(row["test_patch"]),
        "gold_patch_sha256": text_hash(row["patch"]),
        "catalog_sha256": fingerprint(catalog),
        "adapter_patch_sha256": catalog["adapter_patch_sha256"],
        "selection_command": row["pqc_bench"]["execution"]["test_command"],
        "image_id": phase["provenance"]["image_id"],
        "source": {
            "archive": str(archive.relative_to(BENCH)),
            "sha256": digest,
            "prefix": "reference/" + row["instance_id"] + "/",
        },
        **{
            k: report[k]
            for k in (
                "phase_fingerprints",
                "phase_counts",
                "categories",
                "grading_targets",
            )
        },
    }
    target = HERE / "references" / (row["instance_id"] + ".json")
    dump(target, ref)
    row.update(ref["grading_targets"])
    pb = row["pqc_bench"]
    pb["categories"] = {k: ref["categories"][k] for k in TRANSITIONS}
    pb["counts"] = {k: len(v) for k, v in pb["categories"].items()}
    pb["grading"] = {
        "mode": "pr_individual_cases",
        "reference": str(target.relative_to(BENCH)),
        "reference_sha256": fingerprint(ref),
        "adapter": str((HERE / "adapters" / row["instance_id"]).relative_to(BENCH)),
    }
    load_reference(row)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--vectors", type=Path, default=BENCH / "acvp/vectors")
    p.add_argument("--deps", type=Path, default=BENCH / "acvp/deps")
    p.add_argument("--instance-id")
    p.add_argument(
        "--patch",
        type=Path,
        help="Grade a candidate instead of building calibration evidence",
    )
    args = p.parse_args()
    rows = [json.loads(s) for s in (HERE / "instances.jsonl").read_text().splitlines()]
    if args.patch and not args.instance_id:
        p.error("--patch requires --instance-id")
    if args.instance_id and args.instance_id not in {r["instance_id"] for r in rows}:
        p.error("unknown experimental instance")
    if args.instance_id and not args.patch:
        p.error(
            "calibration must cover both tasks; --instance-id is for candidate grading"
        )
    selected = [
        r for r in rows if not args.instance_id or r["instance_id"] == args.instance_id
    ]
    summaries = []
    for row in selected:
        iid = row["instance_id"]
        image = row["pqc_bench"]["execution"]["base_image"]
        directory = args.output / ("candidate" if args.patch else "reference") / iid
        calibration = copy.deepcopy(row)
        calibration["pqc_bench"].pop("grading", None)
        run(
            row if args.patch else calibration,
            HERE / "adapters" / iid,
            directory,
            image,
            phases=("R3",) if args.patch else ("R1", "R2", "R3"),
            candidate=args.patch,
            timeout=3600,
        )
        if not args.patch:
            gold = json.loads((directory / "R3.json").read_text())
            expected = row["pqc_bench"]["derivation"]["expected_pr_cases"]
            if (
                gold["state"] != "COMPLETE"
                or gold["errors"]
                or gold["counts"] != {"PASSED": expected}
            ):
                raise ValueError("gold PR calibration incomplete")
        acvp_dir = args.output / ("candidate-acvp" if args.patch else "acvp") / iid
        report = grade_candidate(
            instance_id=iid,
            row=row,
            image=image,
            output=acvp_dir,
            patches=[("candidate", args.patch.read_bytes())]
            if args.patch
            else gold_plus_acvp_patches(row),
            mode="candidate" if args.patch else "gold-plus-acvp",
            gold_reference=not args.patch,
            vectors_dir=args.vectors,
            deps_dir=args.deps,
            profile=profile(row),
            timeout=3600,
        )
        phases = {
            phase: json.loads((directory / (phase + ".json")).read_text())["counts"]
            for phase in (("R3",) if args.patch else ("R1", "R2", "R3"))
        }
        summary = {
            "instance_id": iid,
            "phases": phases,
            "acvp_status": report["status"],
            "acvp_passed": report["passed_total"],
            "acvp_total": report["published_total"],
        }
        summaries.append(summary)
        print(json.dumps(summary), flush=True)
        dump(args.output / "summary.json", summaries)
        if not args.patch and (
            report["passed_total"] != report["published_total"]
            or report["not_run_total"]
            or report["errored_total"]
        ):
            raise ValueError("gold ACVP calibration incomplete")
    if not args.patch:
        archive = HERE / "evidence/reference.tar.gz"
        archive.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "w:gz") as out:
            out.add(args.output / "reference", arcname="reference")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        for row in rows:
            reference(
                row, args.output / "reference" / row["instance_id"], archive, digest
            )
        (HERE / "instances.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        )
        acvp_archive = HERE / "evidence/acvp.tar.gz"
        with tarfile.open(acvp_archive, "w:gz") as out:
            out.add(args.output / "acvp", arcname="acvp")
        dump(
            HERE / "evidence/artifacts.json",
            [
                {
                    "path": a.name,
                    "bytes": a.stat().st_size,
                    "sha256": hashlib.sha256(a.read_bytes()).hexdigest(),
                }
                for a in (archive, acvp_archive)
            ],
        )
        dump(HERE / "evidence/summary.json", summaries)


if __name__ == "__main__":
    main()
