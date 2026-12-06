"""Validate the published technical revision and opt-in grading scope."""
from collections import Counter
from dataclasses import replace
import pytest
from pqc_bench.acvp import candidate, vectors

TR1 = "ML-DSA-sigGen-FIPS204-tr1"

def test_tr1_adds_720_cases_without_replacing_original_siggen():
    original = candidate.PROFILES["vlang__v-26711"]
    plain = replace(original, seed_adapter="")
    enabled = replace(original, seed_adapter="vlang")
    assert enabled.algorithms == plain.algorithms + (TR1,)
    assert "ML-DSA-sigGen-FIPS204" in enabled.algorithms
    assert enabled.published_cases == 1335
    assert plain.published_cases == 615

def test_published_seed_and_expanded_cases_are_all_accounted_for():
    if not (vectors.VECTORS_DIR / TR1 / "prompt.json").exists():
        pytest.skip("fetch pinned ACVP payloads to validate the published corpus")
    v = vectors.load(TR1)
    import json
    prompt = json.loads((v.directory / "prompt.json").read_text())
    counts = Counter()
    for group in prompt["testGroups"]:
        counts[group["keyFormat"]] += len(group["tests"])
        for case in group["tests"]:
            field = "seed" if group["keyFormat"] == "seed" else "sk"
            assert field in case
            if field == "seed":
                assert len(bytes.fromhex(case[field])) == 32
    assert counts == {"seed": 360, "expanded": 360}
    assert v.case_count == candidate.PUBLISHED_CASES[TR1] == 720
