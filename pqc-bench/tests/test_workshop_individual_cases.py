"""Workshop case identity, PR scope, reproducibility and fail-closed reporting."""

import copy
import json
from pathlib import Path
import re

import pytest

from pqc_bench.individual_cases import (
    fingerprint,
    phase_result,
    text_hash,
    validate_catalog,
)
from pqc_bench.individual_case_report import catalog_groups, markdown, summarize
from pqc_bench.individual_adapters.common import block_end
from pqc_bench.individual_adapters.run import commands
from pqc_bench.individual_adapters.freeze import HISTORICAL_IDS
from pqc_bench.individual_adapters.grading import RETIRED, active_bundles

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / "experiments/individual_cases/adapters"
EXPECTED = {
    "RustCrypto__signatures-877": 180,
    "Xor-el__CryptoLib4Pascal-115": 4158,
    "cloudflare__circl-470": 180,
    "cloudflare__circl-480": 135,
    "cloudflare__circl-512": 31,
    "open-quantum-safe__liboqs-1919": 180,
    "open-quantum-safe__liboqs-2175": 4908,
    "openjdk__jdk-21478": 180,
    "openjdk__jdk-21364": 180,
    "openssl__openssl-26715-a": 47,
    "openssl__openssl-26715-b": 7,
    "orion-rs__orion-431": 180,
    "orion-rs__orion-654": 615,
    "randombit__botan-3893": 225,
    "vlang__v-26711": 64,
}


def bundle(iid):
    return json.loads((BUNDLES / iid / "catalog.json").read_text())


@pytest.mark.parametrize("iid", EXPECTED)
def test_frozen_catalogs_cover_exact_selected_workshop_scope(iid):
    cat = bundle(iid)
    assert len(validate_catalog(cat)) == EXPECTED[iid]
    assert fingerprint(cat)
    assert cat["adapter_patch_sha256"] == text_hash(
        (BUNDLES / iid / "reporting.patch").read_text()
    )
    assert all(
        c["id"].startswith(iid + "::") and c.get("operation") for c in cat["cases"]
    )
    audit = json.loads(
        (ROOT / "validation/test-granularity-20261110.sources.json").read_text()
    )
    entry = next(i for i in audit["instances"] if i["instance_id"] == iid)
    files = {f["path"]: f["sha256"] for f in entry["extracted_source_files"]}
    assert cat["test_patch_sha256"] == entry["test_patch_sha256"]
    assert all(files[path] == digest for path, digest in cat["source_files"].items())
    patch = (BUNDLES / iid / "reporting.patch").read_text()
    edited = re.findall(r"^\+\+\+ b/(.+)$", patch, re.M)
    assert all(path in cat["source_files"] for path in edited)
    assert all(
        "/test" in "/" + path.lower()
        or path.endswith(("_test.go", "_test.v"))
        or path.startswith("CryptoLib.Tests/")
        for path in edited
    )
    assert not any("acvp/drivers" in path for path in edited)


def test_only_the_workshop_instances_have_active_bundles():
    assert active_bundles() == set(EXPECTED)
    # Retired adapters stay on disk only for archived evidence replay.
    assert RETIRED <= {p.name for p in BUNDLES.iterdir() if p.is_dir()}
    assert not RETIRED & set(EXPECTED)


def test_native_filters_and_parent_exclusion_are_preserved():
    assert {c["mode"] for c in bundle("cloudflare__circl-480")["cases"]} == {
        "keyGen",
        "sigGen",
    }
    slh = bundle("cloudflare__circl-512")["cases"]
    assert {c["group"]["tgId"] for c in slh} == {3}
    assert all("/TcID_" in c["native_id"] for c in slh)
    oqs = bundle("open-quantum-safe__liboqs-2175")["cases"]
    assert len([c for c in oqs if c["operation"] == "message_tamper"]) == 4800
    assert not any("signature_tamper" in c["id"] for c in oqs)
    assert all(c["reproducibility"] == "fixed_seed" for c in oqs)
    pascal = bundle("Xor-el__CryptoLib4Pascal-115")["cases"]
    assert len([c for c in pascal if c["unit"] == "trial"]) == 2894
    assert all(
        c["reproducibility"] == "fixed_seed" for c in pascal if c["unit"] == "trial"
    )


def event_log(cat, statuses):
    events = [dict(event="run_start", catalog_sha256=fingerprint(cat))]
    for case, status in zip(cat["cases"], statuses, strict=True):
        if status == "NOT_RUN":
            continue
        events.append(dict(event="case_start", id=case["id"]))
        if status != "ERROR":
            events.append(
                dict(
                    event="case_result",
                    id=case["id"],
                    status=status,
                    reason="observed check",
                )
            )
    events.append(dict(event="run_end"))
    return "".join("PQC_CASE_EVENT " + json.dumps(e) + "\n" for e in events)


def test_same_report_schema_retains_skips_unreached_cases_and_trial_units():
    cat = copy.deepcopy(bundle("vlang__v-26711"))
    cat["cases"] = cat["cases"][:5]
    statuses = ["PASSED", "FAILED", "SKIPPED", "ERROR", "NOT_RUN"]
    log = event_log(cat, statuses)
    result = phase_result(cat, "R3", log, 1)
    report = summarize(cat, result, log, catalog_groups(cat), "mixed observed outcomes")
    assert report["state"] == "INCOMPLETE"
    assert report["counts"] == dict(total=5, **dict.fromkeys(statuses, 1))
    assert [c["status"] for c in report["cases"]] == statuses
    assert sum(x["counts"]["total"] for x in report["groups"]) == 5
    assert sum(x["total"] for x in report["units"].values()) == 5
    assert len(report["cases"]) == 5
    assert "NOT_RUN" in markdown(report)


def test_compiler_failure_is_not_expanded_into_failed_vectors():
    cat = bundle("openjdk__jdk-21364")
    result = phase_result(
        cat, "R2", "javac failed before any vector ran", 2, stage="build"
    )
    report = summarize(
        cat,
        result,
        "javac failed before any vector ran",
        catalog_groups(cat),
        "build failure",
    )
    assert report["counts"]["FAILED"] == 0
    assert report["counts"]["NOT_RUN"] == 180


def test_liboqs_wrapper_preserves_algorithms_and_propagates_failed_child_exit():
    cat = bundle("open-quantum-safe__liboqs-2175")
    row = dict(
        instance_id=cat["instance_id"],
        pqc_bench=dict(execution=dict(test_command=cat["selection_command"])),
    )
    build, test = commands(row)
    assert "pqc_failed=1" in test and test.endswith("exit $pqc_failed")
    assert re.findall(r"SLH_DSA_PURE_[A-Z0-9_]+", test) == re.findall(
        r"SLH_DSA_PURE_[A-Z0-9_]+", cat["selection_command"]
    )
    assert "test_sig" in build


def test_v_build_step_does_not_execute_the_test_twice():
    cat = bundle("vlang__v-26711")
    build, test = commands(
        dict(
            instance_id=cat["instance_id"],
            pqc_bench=dict(execution=dict(test_command=cat["selection_command"])),
        )
    )
    assert "_test.v" not in build
    assert test == cat["selection_command"]


def test_block_boundaries_ignore_quotes_comments_and_nested_blocks():
    source = '{ const char *s = "}"; /* } */ if (ok) { check(); } // }\n} tail'
    assert source[block_end(source, 0) :] == "} tail"


def test_candidate_cannot_rewrite_the_tests_it_is_graded_against(tmp_path):
    from pqc_bench.individual_adapters.run import patch_paths, validate_candidate

    # Protected: files the hidden test patch creates (see run.protected_paths).
    test_patch = "diff --git a/tests/vector.json b/tests/vector.json\nnew file mode 100644\n--- /dev/null\n+++ b/tests/vector.json\n@@ -0,0 +1 @@\n+new\n"
    assert patch_paths(test_patch) == {"tests/vector.json"}
    candidate = tmp_path / "candidate.patch"
    candidate.write_text(test_patch)
    with pytest.raises(ValueError, match="frozen PR tests"):
        validate_candidate({"test_patch": test_patch}, {"source_files": {}}, candidate)
    candidate.write_text(
        test_patch.replace("tests/vector.json", "src/implementation.c")
    )
    validate_candidate({"test_patch": test_patch}, {"source_files": {}}, candidate)
    candidate.write_text("")
    validate_candidate({"test_patch": test_patch}, {"source_files": {}}, candidate)


def test_framework_skips_are_not_counted_as_individual_vectors():
    from pqc_bench.individual_case_report import framework_skips

    log = "00-prep_fipsmodule_cnf.t .. skipped: no FIPS setup\n30-test_ml_dsa.t ............ \nok 1 - running ml_dsa_test\nok 2 # skip Skipping FIPS tests\nok\n"
    assert framework_skips(log) == [
        dict(
            id="30-test_ml_dsa.t::TAP_2",
            unit="executable_invocation",
            status="SKIPPED",
            reason="Skipping FIPS tests",
        )
    ]


def test_grouping_links_to_the_original_grading_parent():
    for iid, prefix in [
        ("openjdk__jdk-21364", "sun/security/provider/acvp/Launcher.java"),
        ("openssl__openssl-26715-a", "30-test_ml_dsa.t"),
        ("randombit__botan-3893", "ml_kem_acvp_kat_encap::PQC ACVP KAT"),
    ]:
        mapping = catalog_groups(bundle(iid))
        assert any(c["native_parent_id"].startswith(prefix) for c in mapping.values())


@pytest.mark.parametrize("iid", EXPECTED)
def test_each_case_maps_to_a_reported_original_pr_parent(iid):
    native_path = (
        ROOT
        / "validation/aaai-workshop-r123-20261110"
        # That run predates the OpenJDK ML-KEM rename and the OpenSSL -a/-b split, whose
        # tasks run the same native test programs as the combined task.
        / HISTORICAL_IDS.get(iid, iid.removesuffix("-a").removesuffix("-b")
                             if iid.startswith("openssl__openssl-26715-") else iid)
        / "r3_test_and_fix.tests.json"
    )
    native = json.loads(native_path.read_text())
    assert all(
        info["native_parent_id"] in native
        for info in catalog_groups(bundle(iid)).values()
    )


def test_arithmetic_case_names_do_not_depend_on_candidate_constants():
    cat = bundle("vlang__v-26711")
    arithmetic = [
        c
        for c in cat["cases"]
        if c["operation"] in ("test_field_to_montgomery_roundtrip", "test_power2_round")
    ]
    assert len(arithmetic) == 12
    assert all("/ValueCase_" in c["id"] for c in arithmetic)
    assert any(c["case_parameters"]["value_expression"] == "q - 1" for c in arithmetic)
    overlay = (BUNDLES / cat["instance_id"] / "reporting.patch").read_text()
    assert "/Value_${val}" not in overlay
