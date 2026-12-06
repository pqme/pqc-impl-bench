"""The entropy corpus is independent of candidate code and random consumption."""

import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from pqc_bench.individual_adapters.fixed_random import (
    IDS,
    OPENSSL_SPLIT_IDS,
    REVISION,
    SEED,
    SIZE,
    OQS_INPUT,
    materialize,
    tape,
)
from pqc_bench.individual_cases import fingerprint, validate_catalog

ROOT = Path(__file__).resolve().parents[1]


def catalog(iid):
    return json.loads(
        (
            ROOT / "experiments/individual_cases/adapters" / iid / "catalog.json"
        ).read_text()
    )


@pytest.mark.parametrize("iid", sorted(IDS - {"openssl__openssl-26715"} | OPENSSL_SPLIT_IDS))
def test_fixed_inputs_are_bound_to_catalog_and_preserve_all_cases(iid):
    c = catalog(iid)
    validate_catalog(c)
    assert c["random_inputs"]["revision"] == REVISION
    assert not any(x["reproducibility"] == "uncontrolled" for x in c["cases"])
    expected = {
        "Xor-el__CryptoLib4Pascal-115": (4158, 2898),
        "open-quantum-safe__liboqs-2175": (4908, 4908),
        "openssl__openssl-26715-a": (47, 38),
        "openssl__openssl-26715-b": (7, 1),
    }
    assert (
        len(c["cases"]),
        sum(x["reproducibility"] == "fixed_seed" for x in c["cases"]),
    ) == expected[iid]
    assert all(
        x["seed"] == SEED for x in c["cases"] if x["reproducibility"] == "fixed_seed"
    )
    for domain, digest in c["random_inputs"]["streams"].items():
        assert hashlib.sha256(tape(iid, domain)).hexdigest() == digest


def test_streams_do_not_depend_on_execution_order_or_other_consumption(tmp_path):
    iid = "open-quantum-safe__liboqs-2175"
    first = tape(iid, "example/keygen")
    second = tape(iid, "example/sign")
    assert first != second != tape("other-instance", "example/sign")
    # Consuming arbitrary prefixes does not change another operation's input.
    assert first[:1] != second[:1]
    assert tape(iid, "example/sign") == second
    c = catalog(iid)
    c["random_inputs"]["streams"] = {
        "example/keygen": hashlib.sha256(first).hexdigest()
    }
    materialize(c, tmp_path)
    assert (tmp_path / "example/keygen.bin").read_bytes() == first
    broken = copy.deepcopy(c)
    broken["random_inputs"]["streams"]["example/keygen"] = "0" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        materialize(broken, tmp_path)
    broken = copy.deepcopy(c)
    broken["random_inputs"]["seed"] = "different"
    assert fingerprint(broken) != fingerprint(c)
    with pytest.raises(ValueError, match="unknown fixed-input recipe"):
        materialize(broken, tmp_path)


@pytest.mark.parametrize(
    "domain", ["../escape", "/absolute", "a/../b", "a//b", "a/./b", "a\\b"]
)
def test_reject_unsafe_domains(domain):
    with pytest.raises(ValueError, match="domain"):
        tape("instance", domain)


def test_native_callback_replays_bytes_and_fails_on_exhaustion(tmp_path):
    cc = shutil.which("cc")
    if not cc:
        pytest.skip("C compiler unavailable")
    data = tape("instance", "a")
    (tmp_path / "a.bin").write_bytes(data)
    helper = OQS_INPUT.replace("/tmp/pqc-fixed-inputs", str(tmp_path)).replace(
        "/tmp/pqc-random.events", str(tmp_path / "trace")
    )
    program = (
        r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
static void (*random_bytes)(uint8_t *, size_t);
static void OQS_randombytes_custom_algorithm(void (*fn)(uint8_t *, size_t)) { random_bytes=fn; }
"""
        + helper
        + r"""
int main(int argc, char **argv) {
    uint8_t a[4096], b[4096];
    pqc_rng("a");
    if (argc > 1 && !strcmp(argv[1], "missing")) pqc_rng("missing");
    random_bytes(a, 7); random_bytes(a + 7, 4089);
    if (argc > 1) random_bytes(b, 1);
    pqc_rng("a"); random_bytes(b, sizeof(b));
    if (memcmp(a,b,sizeof(a))) return 3;
    return fwrite(a,1,sizeof(a),stdout) == sizeof(a) ? 0 : 4;
}
"""
    )
    source = tmp_path / "check.c"
    source.write_text(program)
    binary = tmp_path / "check"
    subprocess.run(
        [cc, "-Wall", "-Werror", str(source), "-o", str(binary)],
        check=True,
        capture_output=True,
    )
    assert subprocess.check_output([str(binary)]) == data
    for arg in ("exhaust", "missing"):
        result = subprocess.run([str(binary), arg], capture_output=True, cwd=tmp_path)
        assert result.returncode != 0


def test_saved_gold_candidate_and_control_evidence():
    import tarfile
    from pqc_bench.individual_cases import phase_result, text_hash

    evidence = ROOT / "experiments/individual_cases/evidence/fixed-inputs-20261113"
    for artifact in json.loads((evidence / "artifacts.json").read_text()):
        raw = (evidence / artifact["path"]).read_bytes()
        assert len(raw) == artifact["bytes"]
        assert hashlib.sha256(raw).hexdigest() == artifact["sha256"]
    summary = json.loads((evidence / "summary.json").read_text())
    assert {s["instance_id"] for s in summary["instances"]} == IDS
    with tarfile.open(evidence / "runs.tar.gz") as archive:

        def read(kind, iid, name):
            return (
                archive.extractfile(f"fixed-inputs/{kind}/{iid}/{name}").read().decode()
            )

        for iid in sorted(IDS):
            # The retired combined OpenSSL task survives only in this archive.
            cat = (json.loads(read("reference", iid, "catalog.json"))
                   if iid == "openssl__openssl-26715" else catalog(iid))
            manifest_hash = fingerprint(cat["random_inputs"])
            results = {}
            for kind in ("reference", "candidate", "negative-controls"):
                c = json.loads(read(kind, iid, "catalog.json"))
                result = json.loads(read(kind, iid, "R3.json"))
                log = read(kind, iid, "R3.log")
                if kind != "negative-controls":
                    assert c == cat
                else:
                    assert c["cases"] == cat["cases"]
                    assert c["random_inputs"] == cat["random_inputs"]
                assert (
                    text_hash(read(kind, iid, "reporting.patch"))
                    == c["adapter_patch_sha256"]
                )
                replay = phase_result(
                    c, "R3", log, result["exit_code"], adapter="events"
                )
                for key in ("counts", "cases", "state", "errors", "log_sha256"):
                    assert replay[key] == result[key]
                assert not result["errors"]
                assert (
                    result["provenance"]["random_inputs"]["manifest_sha256"]
                    == manifest_hash
                )
                trace = read(kind, iid, "R3.random.jsonl")
                assert (
                    text_hash(trace)
                    == result["provenance"]["random_input_trace_sha256"]
                )
                domains = [json.loads(line)["domain"] for line in trace.splitlines()]
                assert domains and set(domains) <= set(cat["random_inputs"]["streams"])
                results[kind] = result
            assert (
                results["reference"]["counts"]
                == results["candidate"]["counts"]
                == {"PASSED": len(cat["cases"])}
            )
            assert results["reference"]["cases"] == results["candidate"]["cases"]
            assert read("reference", iid, "R3.random.jsonl") == read(
                "candidate", iid, "R3.random.jsonl"
            )
            assert results["candidate"]["provenance"]["implementation"] == "candidate"
            assert results["negative-controls"]["counts"]["FAILED"] == 1
            for phase in ("R1", "R2"):
                baseline = json.loads(read("reference", iid, phase + ".json"))
                assert baseline["catalog_sha256"] == fingerprint(cat)
                assert baseline["counts"] == {"NOT_RUN": len(cat["cases"])}
