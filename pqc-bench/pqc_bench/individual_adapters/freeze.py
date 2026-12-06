"""Freeze individual grading targets from the verified workshop gold archives."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile

from pqc_bench.individual_cases import PHASES, fingerprint, read_json, text_hash
from pqc_bench.paths import BENCH
from .comparison import comparison
from .grading import BUNDLES, MODE, TRANSITIONS, active_bundles, load_reference

EVIDENCE = BENCH / "experiments/individual_cases/evidence"
# Gold references re-run on rebuilt base images. Their workshop-20261113 evidence stays as
# history (OpenJDK ML-KEM under its former ID openjdk__jdk-13987b42).
REBUILT_EVIDENCE = {
    "openjdk__jdk-21364": "openjdk-fullclone-20261116",
    "openjdk__jdk-21478": "openjdk-fullclone-20261116",
}
HISTORICAL_IDS = {"openjdk__jdk-21478": "openjdk__jdk-13987b42"}
# OpenSSL #26715 split into ML-DSA (-a) and ML-KEM (-b) tasks (2026-11-17). Their gold references,
# with fixed random inputs, were recorded by the split experiment in a plain
# reference/<iid>/ archive. The combined openssl__openssl-26715 task is retired.
SPLIT_EVIDENCE = {
    "openssl__openssl-26715-a": "experiments/openssl_split/evidence",  # ML-DSA
    "openssl__openssl-26715-b": "experiments/openssl_split/evidence",  # ML-KEM
}


def reference_from_archive(row: dict) -> dict:
    iid = row["instance_id"]
    bundle = BUNDLES / iid
    catalog = read_json(bundle / "catalog.json")
    fixed = bool(catalog.get("random_inputs"))
    from pqc_bench.manual_splits import reviewed_split

    override = reviewed_split(row)
    if iid in SPLIT_EVIDENCE:
        folder = BENCH / SPLIT_EVIDENCE[iid]
        archive = folder / "reference.tar.gz"
        prefix = "reference/" + iid + "/"
    else:
        folder = EVIDENCE / (override["reference_evidence"] if override else
                             REBUILT_EVIDENCE.get(iid) or
                             ("fixed-inputs-20261113" if fixed else "workshop-20261113"))
        archive = folder / ("runs.tar.gz" if fixed else "reference.tar.gz")
        prefix = ("fixed-inputs/" if fixed else "") + "reference/" + iid + "/"
    record = next(a for a in read_json(folder / "artifacts.json") if a["path"] == archive.name)
    if archive.stat().st_size != record["bytes"] or hashlib.sha256(archive.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError(f"reference archive checksum mismatch: {archive}")
    names = {"catalog.json", "reporting.patch"} | {p + ext for p in PHASES for ext in (".json", ".log")}
    with tempfile.TemporaryDirectory(prefix="pqc-reference-") as tmp:
        directory = Path(tmp)
        with tarfile.open(archive) as source:
            for name in names:
                stream = source.extractfile(prefix + name)
                if stream is None:
                    raise ValueError(f"missing reference evidence: {name}")
                (directory / name).write_bytes(stream.read())
        if read_json(directory / "catalog.json") != catalog:
            raise ValueError(f"archived reference catalog differs from shipped adapter: {iid}")
        if (directory / "reporting.patch").read_bytes() != (bundle / "reporting.patch").read_bytes():
            raise ValueError(f"archived reporting overlay differs: {iid}")
        report = comparison(directory)
        phases = [read_json(directory / f"{phase}.json") for phase in PHASES]
    expected = {
        "base_commit": row["base_commit"], "test_patch_sha256": text_hash(row["test_patch"]),
        "implementation_patch_sha256": text_hash(row["patch"]), "implementation": "gold",
        "selection_command": row["pqc_bench"]["execution"]["test_command"],
        "adapter_patch_sha256": text_hash((bundle / "reporting.patch").read_text()),
        "image_id": phases[2]["provenance"]["image_id"],
    }
    for phase in phases:
        if any(phase["provenance"].get(k) != v for k, v in expected.items()) or phase["provenance"].get("execution") == "negative_control":
            raise ValueError(f"reference provenance differs from manifest: {iid}")
    if (phases[2]["state"] != "COMPLETE" or phases[2]["errors"]
            or set(phases[2]["counts"]) - {"PASSED", "SKIPPED"}
            or not report["grading_targets"]["FAIL_TO_PASS"]):
        raise ValueError(f"gold reference is incomplete or has no grading targets: {iid}")
    if fixed and phases[2]["provenance"].get("random_inputs", {}).get("manifest_sha256") != fingerprint(catalog["random_inputs"]):
        raise ValueError("gold reference used different random inputs")
    return {
        "schema_version": 1, "scope": MODE, "instance_id": iid,
        **{k: v for k, v in expected.items() if k not in {"implementation", "implementation_patch_sha256"}},
        "gold_patch_sha256": text_hash(row["patch"]), "catalog_sha256": fingerprint(catalog),
        "source": {"archive": str(archive.relative_to(BENCH)), "sha256": record["sha256"], "prefix": prefix},
        "phase_fingerprints": report["phase_fingerprints"], "phase_counts": report["phase_counts"],
        "categories": report["categories"], "grading_targets": report["grading_targets"],
    }


def freeze(manifests: list[Path]) -> list[dict]:
    """Prepare and verify every updated manifest before replacing any of them."""
    references = {}
    staged = []
    try:
        for manifest in manifests:
            temporary = manifest.with_name(manifest.name + ".individual.tmp")
            staged.append((temporary, manifest))
            seen = set()
            with manifest.open() as source, temporary.open("x") as output:
                for line in source:
                    row = json.loads(line)
                    iid = row["instance_id"]
                    if iid in seen:
                        raise ValueError(f"duplicate instance: {iid}")
                    seen.add(iid)
                    reference = reference_from_archive(row)
                    if iid in references and references[iid] != reference:
                        raise ValueError(f"manifests disagree on reference: {iid}")
                    references[iid] = reference
                    path = BENCH / "grading/individual" / (iid + ".json")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(reference, indent=2) + "\n")
                    row.update(reference["grading_targets"])
                    pb = row["pqc_bench"]
                    pb["categories"] = {k: reference["categories"][k] for k in TRANSITIONS}
                    pb["counts"] = {k: len(v) for k, v in pb["categories"].items()}
                    pb["grading"] = {"mode": MODE, "reference": str(path.relative_to(BENCH)),
                                     "reference_sha256": fingerprint(reference),
                                     "adapter": str((BUNDLES / iid).relative_to(BENCH))}
                    load_reference(row)
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
            if seen != active_bundles():
                raise ValueError(f"freeze requires exactly the {len(active_bundles())} workshop instances")
        for temporary, manifest in staged:
            temporary.replace(manifest)
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
    return [{"instance_id": iid, **{k: len(v) for k, v in ref["grading_targets"].items()}}
            for iid, ref in sorted(references.items())]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append")
    args = parser.parse_args()
    manifests = args.manifest or [BENCH / "instances.jsonl", BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl"]
    print(json.dumps(freeze(manifests), indent=2))


if __name__ == "__main__":
    main()
