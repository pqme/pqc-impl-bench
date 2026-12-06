"""Compact bundles must preserve data, provenance, and evaluation inputs."""

import copy
import gzip
import hashlib
import json
from argparse import Namespace

import pytest

from pqc_bench.acvp.cli import load_instance
from pqc_bench import stage_instance
from pqc_bench.artifacts import REFERENCE, pack, resolve_row, verify_or_restore
from pqc_bench.jsonl import iter_jsonl
from pqc_bench.loader import load_pr_row
from pqc_bench.suite.rows import load_implementation_rows
from pqc_bench.export.sources import read_jsonl
from pqc_bench.manifest import _upsert


@pytest.fixture
def bundle(tmp_path):
    row = {
        "instance_id": "cloudflare__circl-470",
        "repo": "cloudflare/circl",
        "number": 470,
        "title": "Add ML-KEM",
        "problem_statement": "Implement ML-KEM",
        "base_commit": "a" * 40,
        "patch": "diff --git a/file b/file\n+content\n",
        "test_patch": "test\n",
        "rawPullFiles": [{"filename": "file", "patch": "large payload"}],
        "pqc_bench": {"valid": True},
        "FAIL_TO_PASS": ["new"],
        "PASS_TO_PASS": ["existing"],
    }
    other = dict(row, instance_id="cloudflare__circl-480", number=480)
    raw = (
        "\r\n "
        + json.dumps(row, ensure_ascii=False)
        + " \r\n\t\r\n"
        + json.dumps(other)
        + "\n\n"
    ).encode()
    source = tmp_path / "original.jsonl"
    source.write_bytes(raw)
    compact = tmp_path / "bundle" / "index.jsonl"
    info = pack(source, compact)
    return source, compact, row, info


def test_round_trip_preserves_original_bytes_and_all_fields(bundle, tmp_path):
    source, compact, row, info = bundle
    assert info["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert info["rows"] == 2
    assert verify_or_restore(compact) == info
    restored = tmp_path / "restored.jsonl"
    verify_or_restore(compact, restored)
    assert restored.read_bytes() == source.read_bytes()
    assert list(iter_jsonl(compact)) == list(iter_jsonl(source))
    assert load_pr_row(compact, row["instance_id"]) == row
    assert load_instance(compact, row["instance_id"]) == row
    assert load_implementation_rows(compact) == load_implementation_rows(source)
    # Exports need hydrated patches for patch statistics. Inspect the compact
    # index explicitly when checking the storage format.
    assert read_jsonl(compact) == read_jsonl(source)
    metadata = list(iter_jsonl(compact, resolve_artifacts=False))
    assert "patch" not in metadata[0]
    assert metadata[0]["FAIL_TO_PASS"] == row["FAIL_TO_PASS"]
    with pytest.raises(ValueError, match="Restore"):
        _upsert(compact, row)
    with pytest.raises(ValueError, match="new output"):
        pack(source, compact)
    with pytest.raises(ValueError, match="new output"):
        verify_or_restore(compact, source)


def test_bad_artifacts_and_metadata_are_not_graded(bundle, tmp_path):
    _, compact, _, _ = bundle
    row = next(iter_jsonl(compact, resolve_artifacts=False))
    changed = copy.deepcopy(row)
    changed["base_commit"] = "b" * 40
    with pytest.raises(ValueError, match="metadata differs"):
        resolve_row(changed, compact)
    lines = compact.read_text().splitlines(keepends=True)
    compact.write_text(json.dumps(changed) + "\n" + "".join(lines[1:]))
    with pytest.raises(ValueError, match="metadata differs"):
        read_jsonl(compact)
    compact.write_text("".join(lines))
    changed = copy.deepcopy(row)
    changed[REFERENCE]["path"] = "../outside.json.gz"
    with pytest.raises(ValueError, match="paths must stay"):
        resolve_row(changed, compact)
    changed = copy.deepcopy(row)
    changed[REFERENCE]["version"] = 99
    with pytest.raises(ValueError, match="Unsupported"):
        resolve_row(changed, compact)
    blob = compact.parent / row[REFERENCE]["path"]
    blob.write_bytes(gzip.compress(b"{}"))
    with pytest.raises(ValueError, match="checksum"):
        load_pr_row(compact, row["instance_id"])
    with pytest.raises(ValueError, match="checksum"):
        read_jsonl(compact)
    restored = tmp_path / "must-not-exist.jsonl"
    with pytest.raises(ValueError, match="checksum"):
        verify_or_restore(compact, restored)
    assert not restored.exists()


def test_index_reordering_fails_bundle_provenance(bundle):
    _, compact, _, _ = bundle
    lines = compact.read_text().splitlines(keepends=True)
    compact.write_text("".join(reversed(lines)))
    with pytest.raises(ValueError, match="provenance mismatch"):
        verify_or_restore(compact)


def test_failed_pack_never_publishes_an_index(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text('{"instance_id":"duplicate"}\n{"instance_id":"duplicate"}\n')
    output = tmp_path / "index.jsonl"
    with pytest.raises(ValueError, match="duplicate"):
        pack(source, output)
    assert not output.exists()
    assert not output.with_name(output.name + ".provenance.json").exists()


def test_staging_compact_input_produces_self_contained_row(
    bundle, tmp_path, monkeypatch
):
    _, compact, row, _ = bundle
    monkeypatch.setattr(stage_instance, "ROWS_DIR", tmp_path / "staged")
    assert (
        stage_instance.cmd_extract(
            Namespace(source=compact, instance_id=row["instance_id"])
        )
        == 0
    )
    staged = stage_instance.ROWS_DIR / (row["instance_id"] + ".jsonl")
    assert json.loads(staged.read_text()) == row
