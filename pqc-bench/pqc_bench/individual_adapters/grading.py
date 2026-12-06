"""Frozen reference targets and candidate scoring for individual PR cases."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from pqc_bench.individual_cases import fingerprint, read_json, text_hash, validate_phase
from pqc_bench.individual_case_report import catalog_groups, summarize
from pqc_bench.paths import BENCH

MODE = "pr_individual_cases"
BUNDLES = BENCH / "experiments/individual_cases/adapters"
# Adapters kept only so archived evidence still replays; they are not workshop tasks. The
# combined OpenSSL #26715 task was split into -a (ML-DSA) and -b (ML-KEM) on 2026-11-17.
RETIRED = frozenset({"openssl__openssl-26715"})
TRANSITIONS = (
    "R2_FAIL_TO_R3_PASS", "R2_NOT_RUN_TO_R3_PASS", "R2_PASS_TO_R3_PASS",
    "R2_PASS_TO_R3_FAIL", "R2_FAIL_TO_R3_FAIL",
)


def active_bundles() -> set[str]:
    """Instance IDs of the current workshop tasks, excluding retired adapters."""
    return {p.name for p in BUNDLES.iterdir() if p.is_dir()} - RETIRED


def checked_path(root: Path, value: str) -> Path:
    path = (root / value).resolve()
    if Path(value).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError("grading paths must stay inside the benchmark directory")
    return path


def load_reference(row: dict, root: Path = BENCH) -> tuple[dict, dict]:
    """Check the frozen manifest, reference and adapter agree before any scoring."""
    from pqc_bench.manual_splits import reviewed_split

    reviewed_split(row)
    config = row["pqc_bench"].get("grading", {})
    if config.get("mode") != MODE:
        raise ValueError("manifest has no frozen individual-case grading reference")
    reference = read_json(checked_path(root, config["reference"]))
    if fingerprint(reference) != config["reference_sha256"]:
        raise ValueError("grading reference fingerprint mismatch")
    bundle = checked_path(root, config["adapter"])
    catalog = read_json(bundle / "catalog.json")
    if reference.get("schema_version") != 1 or reference.get("scope") != MODE:
        raise ValueError("unsupported grading reference")
    for key, expected in {
        "instance_id": row["instance_id"], "base_commit": row["base_commit"],
        "test_patch_sha256": text_hash(row["test_patch"]),
        "gold_patch_sha256": text_hash(row["patch"]),
        "catalog_sha256": fingerprint(catalog),
        "adapter_patch_sha256": text_hash((bundle / "reporting.patch").read_text()),
        "selection_command": row["pqc_bench"]["execution"]["test_command"],
    }.items():
        if reference.get(key) != expected:
            raise ValueError(f"grading reference differs from manifest/adapter: {key}")
    if catalog.get("validation_control"):
        raise ValueError("failure controls cannot be grading references")
    targets = reference["grading_targets"]
    known = {case["id"] for case in catalog["cases"]}
    for name in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        ids = targets[name]
        if len(set(ids)) != len(ids) or not set(ids) <= known or row[name] != ids:
            raise ValueError(f"manifest targets differ from frozen reference: {name}")
    if not targets["FAIL_TO_PASS"] or set(targets["FAIL_TO_PASS"]) & set(targets["PASS_TO_PASS"]):
        raise ValueError("reference needs nonempty, disjoint grading targets")
    categories = reference["categories"]
    if (targets["FAIL_TO_PASS"] != categories["R2_FAIL_TO_R3_PASS"] + categories["R2_NOT_RUN_TO_R3_PASS"]
            or targets["PASS_TO_PASS"] != categories["R2_PASS_TO_R3_PASS"]):
        raise ValueError("reference targets disagree with reference transitions")
    for key in TRANSITIONS:
        if (row["pqc_bench"]["categories"][key] != categories[key]
                or row["pqc_bench"]["counts"][key] != len(categories[key])):
            raise ValueError("manifest transition metadata differs from frozen reference")
    return reference, catalog


def score(row: dict, directory: Path, root: Path = BENCH) -> dict:
    """Score R3 against reference targets; never infer targets from a candidate."""
    reference, catalog = load_reference(row, root)
    result = read_json(directory / "R3.json")
    if read_json(directory / "catalog.json") != catalog:
        raise ValueError("evaluation catalog differs from frozen reference")
    if text_hash((directory / "reporting.patch").read_text()) != reference["adapter_patch_sha256"]:
        raise ValueError("evaluation reporting overlay differs from frozen reference")
    if result["phase"] != "R3":
        raise ValueError("candidate scoring requires R3 evidence")
    validate_phase(catalog, result)
    provenance = result["provenance"]
    if provenance.get("execution") == "negative_control" or provenance.get("implementation") not in {"gold", "candidate"}:
        raise ValueError("only gold or candidate implementation evidence can be scored")
    for key in ("base_commit", "test_patch_sha256", "adapter_patch_sha256", "selection_command"):
        if provenance.get(key) != reference[key]:
            raise ValueError(f"candidate execution differs from frozen reference: {key}")
    # Scrubbed images are derived from the frozen base; the runner verified the label.
    if provenance.get("base_image_id", provenance.get("image_id")) != reference["image_id"]:
        raise ValueError("candidate execution differs from frozen reference: image_id")
    if not provenance.get("implementation_patch_sha256"):
        raise ValueError("missing evaluated patch fingerprint")
    if provenance["implementation"] == "gold" and provenance["implementation_patch_sha256"] != reference["gold_patch_sha256"]:
        raise ValueError("gold patch fingerprint differs from reference")
    if provenance["implementation"] == "candidate":
        from pqc_bench.manual_splits import candidate_test_patch, reviewed_split

        split = reviewed_split(row)
        if split is not None:
            metadata = split.get("cargo_test_metadata")
            if metadata and provenance.get("cargo_test_metadata_sha256") != fingerprint(metadata):
                raise ValueError("candidate test metadata differs from reviewed manual split")
            exact_gold = provenance["implementation_patch_sha256"] == reference["gold_patch_sha256"]
            applied, shared = candidate_test_patch(row, catalog, row["patch"] if exact_gold else "")
            omitted = [] if applied == row["test_patch"] else sorted(shared)
            if (provenance.get("applied_test_patch_sha256") != text_hash(applied)
                    or provenance.get("omitted_unselected_test_paths") != omitted):
                raise ValueError("candidate test selection differs from reviewed manual split")
    if catalog.get("random_inputs") and result["state"] not in {"BUILD_ERROR", "SETUP_ERROR"}:
        # No case can pass without staging the catalog's fixed entropy fixtures.
        if any(case["status"] == "PASSED" for case in result["cases"].values()) and (
            provenance.get("random_inputs", {}).get("manifest_sha256") != fingerprint(catalog["random_inputs"])
        ):
            raise ValueError("candidate fixed random inputs differ from reference")
    observed = summarize(catalog, result, (directory / "R3.log").read_text(),
                         catalog_groups(catalog), "individual-case grading")
    categories = {case: kind for kind, ids in reference["categories"].items() for case in ids}
    target_kind = {case: kind for kind, ids in reference["grading_targets"].items() for case in ids}
    cases = [{**case, "reference_transition": categories[case["id"]],
              "grading_target": target_kind.get(case["id"])} for case in observed["cases"]]
    totals = {}
    for name, ids in reference["grading_targets"].items():
        counts = Counter(result["cases"][case]["status"] for case in ids)
        totals[name] = {"total": len(ids), **{status: counts[status] for status in
                        ("PASSED", "FAILED", "SKIPPED", "ERROR", "NOT_RUN")},
                        "pass_rate": counts["PASSED"] / len(ids) if ids else None}
    return {
        "schema_version": 1, "scope": MODE, "instance_id": row["instance_id"],
        "status": "VALID", "resolved": all(t["PASSED"] == t["total"] for t in totals.values()),
        "reference_sha256": fingerprint(reference), "catalog_sha256": fingerprint(catalog),
        "result_sha256": fingerprint(result), "implementation": provenance["implementation"],
        "implementation_patch_sha256": provenance["implementation_patch_sha256"],
        "state": result["state"], "diagnostics": result["errors"],
        "targets": totals, "counts": observed["counts"],
        "operations": observed["operations"], "groups": observed["groups"], "cases": cases,
    }
