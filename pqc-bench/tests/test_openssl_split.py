"""The OpenSSL split preserves the original PR case set and separates families."""

import json
from pathlib import Path
import sys

from pqc_bench.individual_cases import text_hash, validate_catalog
from pqc_bench.paths import BENCH

EXPERIMENT = BENCH / "experiments/openssl_split"
ORIGINAL = "openssl__openssl-26715"


def rows():
    return [
        json.loads(line)
        for line in (EXPERIMENT / "instances.jsonl").read_text().splitlines()
    ]


def test_split_partitions_all_original_pr_cases():
    import tarfile

    # The retired combined task's catalog is kept in the fixed-input evidence archive.
    archive = BENCH / "experiments/individual_cases/evidence/fixed-inputs-20261113/runs.tar.gz"
    with tarfile.open(archive) as source:
        original = json.load(
            source.extractfile(f"fixed-inputs/reference/{ORIGINAL}/catalog.json")
        )
    seen = set()
    for row in rows():
        bundle = EXPERIMENT / "adapters" / row["instance_id"]
        catalog = json.loads((bundle / "catalog.json").read_text())
        validate_catalog(catalog)
        family = row["pqc_bench"]["algorithm_family"]
        assert {c["algorithm"] for c in catalog["cases"]} == {family}
        keys = {c["id"].split("::", 1)[1] for c in catalog["cases"]}
        expected = {
            c["id"].split("::", 1)[1]
            for c in original["cases"]
            if c["algorithm"] == family
        }
        assert keys == expected
        assert not keys & seen
        seen |= keys
        assert catalog["test_patch_sha256"] == text_hash(row["test_patch"])
        assert catalog["adapter_patch_sha256"] == text_hash(
            (bundle / "reporting.patch").read_text()
        )
        assert (
            catalog["selection_command"]
            == row["pqc_bench"]["execution"]["test_command"]
        )
        opposite = "ml_kem" if family == "ML-DSA" else "ml_dsa"
        assert all(opposite not in p for p in catalog["source_files"])
        assert all(
            opposite not in domain for domain in catalog["random_inputs"]["streams"]
        )
    assert len(seen) == 54


def test_upstream_boundary_and_implementation_test_partition():
    dsa, kem = rows()
    assert dsa["pqc_bench"]["derivation"]["upstream_head"] == kem["base_commit"]
    for row in (dsa, kem):
        for kind in ("patch", "test_patch"):
            paths = [
                s.split()[2][2:]
                for s in row[kind].splitlines()
                if s.startswith("diff --git ")
            ]
            assert paths
            assert all(
                p.startswith(("test/", "fuzz/")) == (kind == "test_patch")
                for p in paths
            )
        family = row["pqc_bench"]["algorithm_family"]
        other = "ML-KEM" if family == "ML-DSA" else "ML-DSA"
        for key in ("issue", "acvp_issue"):
            assert other not in json.dumps(row[key]["requirements"])
            assert other not in json.dumps(row[key]["interface"])
        # ML-DSA's target implementation must not be supplied to the ML-DSA task.
        if family == "ML-DSA":
            assert "crypto/ml_kem/" not in row["patch"]
        else:
            assert "diff --git a/crypto/ml_dsa/" not in row["patch"]


def test_split_acvp_profiles_have_disjoint_complete_scopes():
    sys.path.insert(0, str(EXPERIMENT))
    try:
        from validate import profile

        dsa, kem = [profile(r) for r in rows()]
        assert dsa.published_cases == 615
        assert kem.published_cases == 435
        assert not set(dsa.algorithms) & set(kem.algorithms)
    finally:
        sys.path.remove(str(EXPERIMENT))


def test_split_references_and_saved_calibrations():
    import hashlib
    import tarfile
    from pqc_bench.individual_adapters.grading import load_reference
    from pqc_bench.individual_cases import validate_phase

    evidence = EXPERIMENT / "evidence"
    for item in json.loads((evidence / "artifacts.json").read_text()):
        data = (evidence / item["path"]).read_bytes()
        assert len(data) == item["bytes"]
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
    with tarfile.open(evidence / "reference.tar.gz") as archive:
        for row in rows():
            reference, catalog = load_reference(row)
            assert (
                len(row["FAIL_TO_PASS"])
                == row["pqc_bench"]["derivation"]["expected_pr_cases"]
            )
            assert row["PASS_TO_PASS"] == []
            for phase in ("R1", "R2", "R3"):
                data = json.load(
                    archive.extractfile(reference["source"]["prefix"] + phase + ".json")
                )
                validate_phase(catalog, data)
                assert data["provenance"]["network"] == "none"
                status = "PASSED" if phase == "R3" else "NOT_RUN"
                assert data["counts"] == {status: len(catalog["cases"])}
    summaries = json.loads((evidence / "summary.json").read_text())
    assert {s["instance_id"] for s in summaries} == {r["instance_id"] for r in rows()}
    assert sum(s["acvp_passed"] for s in summaries) == 1050
    assert all(s["acvp_passed"] == s["acvp_total"] for s in summaries)
