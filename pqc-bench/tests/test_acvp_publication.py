"""ACVP publication is lossless and cannot silently change the default PR task."""

import hashlib
import json
from pathlib import Path

import pytest

from pqc_bench.acvp.publication import ACVP_ROOT, PATCH_FILES, load_acvp_fields, sync_acvp_fields

BENCH = Path(__file__).resolve().parents[1]
INSTANCE = "cloudflare__circl-480"


def test_published_fields_match_reviewed_sources_and_mirror():
    overlay = {
        row['instance_id']: {k: v for k, v in row.items() if k != 'instance_id'}
        for row in map(json.loads, (ACVP_ROOT / 'issues/tasks.jsonl').read_text().splitlines())
    }
    assert set(overlay) == set(PATCH_FILES)
    assert {p.relative_to(ACVP_ROOT / 'patches').as_posix()
            for p in (ACVP_ROOT / 'patches').glob('*/*.patch')} == {
        f'{iid}/{name}' for iid, name in PATCH_FILES.items() if name
    }
    fingerprints = []
    for name in ('instances.jsonl', 'instances.direct_pqc.implementations.nist_standard.jsonl'):
        records = {}
        patched = 0
        with (BENCH / name).open() as source:
            for line in source:
                row = json.loads(line)
                iid = row['instance_id']
                assert iid not in records
                expected = load_acvp_fields(iid)
                assert row['acvp_issue'] == expected['acvp_issue'] == overlay[iid]
                assert row['acvp_patch'] == expected['acvp_patch']
                patched += bool(row['acvp_patch'])
                records[iid] = hashlib.sha256(line.encode()).hexdigest()
        assert set(records) == set(PATCH_FILES)
        assert patched == 9
        fingerprints.append(records)
    assert fingerprints[0] == fingerprints[1]


def test_sync_preserves_existing_fields_and_is_idempotent(tmp_path):
    manifest = tmp_path / 'instances.jsonl'
    original = {'instance_id': INSTANCE, 'patch': 'gold\n', 'test_patch': 'PR tests\n',
                'issue': {'problem_statement': 'PR task', 'requirements': ['PR requirement'],
                          'interface': []}, 'FAIL_TO_PASS': ['target'], 'pqc_bench': {'counts': {}}}
    manifest.write_text(json.dumps(original) + '\n')
    assert sync_acvp_fields(manifest) == 1
    first = manifest.read_bytes()
    row = json.loads(first)
    assert {k: v for k, v in row.items() if not k.startswith('acvp_')} == original
    assert sync_acvp_fields(manifest) == 1
    assert manifest.read_bytes() == first


@pytest.mark.parametrize('bad_row', [
    {'instance_id': 'unknown__repo-1'},
    {'instance_id': INSTANCE, '_pqc_bench_artifact': {}},
    {'instance_id': INSTANCE},  # duplicate of the first row
])
def test_failed_sync_leaves_original_file_intact(tmp_path, bad_row):
    manifest = tmp_path / 'instances.jsonl'
    original = json.dumps({'instance_id': INSTANCE}) + '\n' + json.dumps(bad_row) + '\n'
    manifest.write_text(original)
    with pytest.raises(ValueError):
        sync_acvp_fields(manifest)
    assert manifest.read_text() == original
    assert list(tmp_path.iterdir()) == [manifest]


def test_missing_patch_cannot_be_published_as_empty(tmp_path):
    (tmp_path / 'issues').mkdir()
    (tmp_path / 'issues' / f'{INSTANCE}.md').write_bytes(
        (ACVP_ROOT / 'issues' / f'{INSTANCE}.md').read_bytes())
    with pytest.raises(ValueError, match='patch files differ'):
        load_acvp_fields(INSTANCE, tmp_path)


def test_unexpected_patch_cannot_be_ignored(tmp_path):
    iid = 'cloudflare__circl-512'
    (tmp_path / 'issues').mkdir()
    (tmp_path / 'issues' / f'{iid}.md').write_bytes(
        (ACVP_ROOT / 'issues' / f'{iid}.md').read_bytes())
    directory = tmp_path / 'patches' / iid
    directory.mkdir(parents=True)
    (directory / 'unexpected.patch').write_text('unexpected modification')
    with pytest.raises(ValueError, match='patch files differ'):
        load_acvp_fields(iid, tmp_path)
