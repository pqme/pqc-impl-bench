"""Streaming must preserve row content, early lookup, and failure behavior."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from pqc_bench.dataset import split_nist_implementations as nist
from pqc_bench.dataset import split_by_pqc_relation as relation
from pqc_bench.export.sources import read_jsonl
from pqc_bench.jsonl import iter_jsonl, iter_lines
from pqc_bench.loader import load_pr_row
from pqc_bench.manifest import _upsert


def test_lines_preserve_whitespace_and_decode_lazily(tmp_path):
    source = tmp_path / "rows.jsonl"
    source.write_bytes(b'\r\n {"name":"caf\xc3\xa9"} \r\n\t\r\ninvalid\n')
    assert list(iter_lines(source)) == ['\n', ' {"name":"café"} \n', '\t\n', 'invalid\n']
    rows = iter_jsonl(source)
    assert next(rows) == {"name": "café"}
    with pytest.raises(json.JSONDecodeError):
        next(rows)


def test_missing_file_policy_belongs_to_caller(tmp_path):
    source = tmp_path / "missing.jsonl"
    with pytest.raises(FileNotFoundError):
        list(iter_jsonl(source))
    assert read_jsonl(source) == []


def test_export_streams_and_does_not_hide_invalid_json(tmp_path):
    source = tmp_path / "rows.jsonl"
    source.write_text('\n {"a": 1} \n{"b": 2}\n')
    with patch.object(Path, "read_text", side_effect=AssertionError("whole-file read")):
        assert read_jsonl(source) == [{"a": 1}, {"b": 2}]
    source.write_text('{"a": 1}\ninvalid\n')
    with pytest.raises(json.JSONDecodeError):
        read_jsonl(source)


def test_loader_stops_at_requested_row_and_retains_single_row_errors(tmp_path):
    source = tmp_path / "rows.jsonl"
    source.write_text('\n{"instance_id":"found"}\ninvalid\n')
    assert load_pr_row(source, "found") == {"instance_id": "found"}
    with pytest.raises(SystemExit, match="multiple rows"):
        load_pr_row(source)
    with pytest.raises(json.JSONDecodeError):
        load_pr_row(source, "absent")


def test_upsert_keeps_sorted_last_duplicate_wins_and_unicode(tmp_path):
    source = tmp_path / "rows.jsonl"
    source.write_text('\n{"instance_id":"z", "v":0}\n'
                      '{"instance_id":"a", "v":1}\n'
                      '{"instance_id":"z", "v":2}\n')
    replacement = {"instance_id": "a", "name": "café"}
    with patch.object(Path, "read_text", side_effect=AssertionError("whole-file read")):
        assert _upsert(source, replacement) == source
    assert source.read_text() == ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in [
        replacement, {"instance_id": "z", "v": 2},
    ])
    before = source.read_bytes() + b'invalid\n'
    source.write_bytes(before)
    with pytest.raises(json.JSONDecodeError):
        _upsert(source, {"instance_id": "new"})
    assert source.read_bytes() == before


@patch.dict("pqc_bench.taxonomy._PQC_RELATION_BY_INSTANCE", {"example__hqc-1": "implements", "example__fix-1": "fixes-algorithm"})
def test_partition_commands_preserve_text_and_count_blanks(tmp_path, capsys, monkeypatch):
    source = tmp_path / "rows.jsonl"
    rows = [
        ' {"instance_id":"cloudflare__circl-470", "title":"Add ML-KEM"} ',
        '{"instance_id": "example__hqc-1", "title":"Adds HQC"}',
        '{"instance_id":"example__fix-1"}',
    ]
    source.write_text('\n' + '\n'.join(rows) + '\n')
    other = tmp_path / "other.jsonl"
    # The input may also be an output: classification must finish before writes.
    with patch.object(Path, "read_text", side_effect=AssertionError("whole-file read")):
        assert nist.main(["--input", str(source), "--nist-out", str(source),
                          "--non-nist-out", str(other)]) == 0
    assert "read 4 rows" in capsys.readouterr().out
    assert source.read_text() == rows[0] + '\n'
    assert other.read_text() == rows[1] + '\n'
    source.write_text('\n' + '\n'.join(rows) + '\n')
    monkeypatch.setattr(relation, "INSTANCES", source)
    monkeypatch.setattr(relation, "DIRECT_OUT", source)
    monkeypatch.setattr(relation, "SURROUND_OUT", other)
    monkeypatch.setattr(relation, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["split"])
    with patch.object(Path, "read_text", side_effect=AssertionError("whole-file read")):
        assert relation.main() == 0
    assert source.read_text() == '\n'.join(rows) + '\n'
    assert other.read_text() == ''
