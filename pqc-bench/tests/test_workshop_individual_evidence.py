"""Replay the real gold/failure-control logs for every workshop adapter offline."""

import hashlib
import json
from pathlib import Path
import tarfile

import pytest

from pqc_bench.individual_adapters.freeze import HISTORICAL_IDS, REBUILT_EVIDENCE, SPLIT_EVIDENCE
from pqc_bench.individual_adapters.grading import RETIRED  # combined OpenSSL task, replaced by the -a/-b split
from pqc_bench.individual_cases import compare, fingerprint, phase_result

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "experiments/individual_cases/evidence/workshop-20261113"
BUNDLES = ROOT / "experiments/individual_cases/adapters"
# The OpenSSL split tasks postdate this archive; tests/test_openssl_split.py replays their evidence.
IDS = sorted(path.name for path in BUNDLES.iterdir() if path.is_dir() and path.name not in SPLIT_EVIDENCE)


@pytest.fixture(scope="module")
def runs():
    result = {}
    for kind in ("reference", "negative-controls"):
        files = {}
        with tarfile.open(EVIDENCE / (kind + ".tar.gz"), "r:gz") as archive:
            for member in archive:
                if not member.isfile():
                    continue
                path = Path(member.name)
                if len(path.parts) != 3 or path.name not in (
                    "catalog.json",
                    "R1.json",
                    "R2.json",
                    "R3.json",
                    "R3.log",
                ):
                    continue
                value = archive.extractfile(member).read().decode()
                files[(path.parts[1], path.name)] = (
                    json.loads(value) if path.suffix == ".json" else value
                )
        result[kind] = files
    # Manual Rust splits supersede the old gold reference, while the original
    # injected-failure controls still demonstrate the same reporting behavior.
    for spec_path in sorted((ROOT / "patch_splits").glob("*.json")):
        spec = json.loads(spec_path.read_text())
        iid = spec["instance_id"]
        current = json.loads((BUNDLES / iid / "catalog.json").read_text())
        historical = dict(current, test_patch_sha256=spec["input_test_patch_sha256"])
        assert result["reference"][iid, "catalog.json"] == historical
        assert result["negative-controls"][iid, "catalog.json"]["test_patch_sha256"] == spec["input_test_patch_sha256"]
        reference = json.loads((ROOT / "grading/individual" / (iid + ".json")).read_text())
        archive_path = ROOT / reference["source"]["archive"]
        assert archive_path.parent.name == spec["reference_evidence"]
        assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == reference["source"]["sha256"]
        with tarfile.open(archive_path, "r:gz") as archive:
            for name in ("catalog.json", "R1.json", "R2.json", "R3.json", "R3.log"):
                value = archive.extractfile(reference["source"]["prefix"] + name).read().decode()
                result["reference"][iid, name] = json.loads(value) if name.endswith(".json") else value
        assert result["reference"][iid, "catalog.json"] == current
        assert current["test_patch_sha256"] == spec["test_patch_sha256"]
        for phase in ("R1", "R2", "R3"):
            provenance = result["reference"][iid, phase + ".json"]["provenance"]
            assert provenance["test_patch_sha256"] == spec["test_patch_sha256"]
            assert provenance["implementation_patch_sha256"] == spec["gold_patch_sha256"]
    # OpenJDK gold references and controls were re-run on rebuilt (full-clone) base images;
    # the ML-KEM task was renamed from its former commit-based ID at the same time.
    for iid, folder in REBUILT_EVIDENCE.items():
        reference = json.loads((ROOT / "grading/individual" / (iid + ".json")).read_text())
        archive_path = ROOT / reference["source"]["archive"]
        assert archive_path.parent.name == folder
        assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == reference["source"]["sha256"]
        for kind in ("reference", "negative-controls"):
            with tarfile.open(archive_path.parent / (kind + ".tar.gz"), "r:gz") as archive:
                for name in ("catalog.json", "R1.json", "R2.json", "R3.json", "R3.log"):
                    member = f"{kind}/{iid}/{name}"
                    if kind == "negative-controls" and name in ("R1.json", "R2.json"):
                        continue
                    value = archive.extractfile(member).read().decode()
                    result[kind][iid, name] = json.loads(value) if name.endswith(".json") else value
        assert result["reference"][iid, "R3.json"]["provenance"]["image_id"] == reference["image_id"]
    return result


@pytest.mark.parametrize("iid", IDS)
def test_reference_and_injected_failure_replay_for_every_adapter(iid, runs):
    gold = runs["reference"]
    control = runs["negative-controls"]
    cat = gold[iid, "catalog.json"]
    current = json.loads((BUNDLES / iid / "catalog.json").read_text())
    if current.get("random_inputs"):
        # This archive intentionally retains the original uncontrolled run.
        # Fixed-input gold/candidate evidence is validated separately.
        assert {c["id"] for c in cat["cases"]} == {c["id"] for c in current["cases"]}
        assert cat["source_files"] == current["source_files"]
        assert cat["test_patch_sha256"] == current["test_patch_sha256"]
    else:
        assert cat == current
    assert control[iid, "catalog.json"]["cases"] == cat["cases"]
    for files in (gold, control):
        c = files[iid, "catalog.json"]
        observed = files[iid, "R3.json"]
        log = files[iid, "R3.log"]
        replay = phase_result(
            c, "R3", log, observed["exit_code"], adapter=observed["adapter"]
        )
        assert observed["catalog_sha256"] == fingerprint(c)
        for key in ("cases", "counts", "state", "errors", "log_sha256"):
            assert replay[key] == observed[key]
        assert not observed["errors"]
    assert gold[iid, "R3.json"]["state"] == "COMPLETE"
    assert gold[iid, "R3.json"]["counts"].get("FAILED", 0) == 0
    assert control[iid, "R3.json"]["counts"]["FAILED"] == 1
    assert control[iid, "R3.json"]["provenance"]["execution"] == "negative_control"
    assert gold[iid, "R3.json"]["provenance"]["implementation"] == "gold"
    # Each baseline was actually run; missing implementation never becomes fake failures.
    for phase in ("R1", "R2"):
        assert gold[iid, phase + ".json"]["counts"] == {"NOT_RUN": len(cat["cases"])}

    # Reclassify original phase evidence with today's names and target policy.
    comparison = compare(cat, [gold[iid, phase + ".json"] for phase in ("R1", "R2", "R3")])
    passed = gold[iid, "R3.json"]["counts"]["PASSED"]
    assert comparison["counts"]["R2_FAIL_TO_R3_PASS"] == 0
    assert comparison["counts"]["R2_NOT_RUN_TO_R3_PASS"] == passed
    assert len(comparison["grading_targets"]["FAIL_TO_PASS"]) == passed
    assert len(comparison["r2_not_run_reasons"]) == passed
    assert comparison["grading_targets"]["PASS_TO_PASS"] == []


def test_all_archives_match_published_hashes_and_summary():
    for artifact in json.loads((EVIDENCE / "artifacts.json").read_text()):
        data = (EVIDENCE / artifact["path"]).read_bytes()
        assert len(data) == artifact["bytes"]
        assert hashlib.sha256(data).hexdigest() == artifact["sha256"]
    summary = json.loads((EVIDENCE / "summary.json").read_text())
    historical = {HISTORICAL_IDS.get(iid, iid) for iid in IDS} | RETIRED  # this archive predates renames
    assert {row["instance_id"] for row in summary["reference"]} == historical
    assert {row["instance_id"] for row in summary["negative_controls"]} == historical
    assert all(
        row["transition_counts"]["STRICT_FAIL_TO_PASS"] == 0
        for row in summary["reference"]
    )
    smoke = {row["kind"]: row for row in summary["candidate_mode_smoke"]}
    assert smoke["gold-patch-as-candidate"]["counts"]["PASSED"] == 180
    assert smoke["empty-candidate"]["counts"]["NOT_RUN"] == 180
