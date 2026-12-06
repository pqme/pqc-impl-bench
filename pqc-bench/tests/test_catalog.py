"""The catalog consolidates labels without silently reclassifying instances."""

import json

import pytest

from pqc_bench.catalog import INSTANCES, column, load_catalog, validate
from pqc_bench.paths import BENCH


def test_catalog_contains_only_the_workshop_instances():
    ids = {json.loads(line)["instance_id"] for line in (BENCH / "instances.jsonl").open()}
    assert len(ids) == 15
    assert set(INSTANCES) == ids
    assert all(r.get("benchmark") for r in INSTANCES.values())
    assert all(r.get("findings") for r in INSTANCES.values())
    assert set(column("nist_revision").values()) == {"final-fips"}


def test_catalog_resolves_all_benchmark_references():
    assert (
        validate(BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl")
        == []
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"schema_version": 1, "instances": {}, "instances": {}}',
        '{"schema_version": 99, "instances": {}}',
        '{"schema_version":1,"instances":{"a":{"repo":"a/b","nist_revision":"guess"}}}',
        '{"schema_version":1,"instances":{"a":{"repo":"a/b","recipe":"../outside"}}}',
    ],
)
def test_catalog_rejects_ambiguous_or_invalid_data(tmp_path, text):
    path = tmp_path / "catalog.json"
    path.write_text(text)
    with pytest.raises(ValueError):
        load_catalog(path)
