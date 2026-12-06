"""Patch accounting must preserve unknowns, binary files, and shared paths."""

import json
import subprocess
from unittest.mock import patch

import pytest

from pqc_bench.export.patch_stats import github_statistics, patch_rows, patch_statistics, patch_summary

ADD = """diff --git a/code.txt b/code.txt
new file mode 100644
--- /dev/null
+++ b/code.txt
@@ -0,0 +1,2 @@
+first
+second
"""


def test_real_git_counts_and_missing_payload():
    stats, paths = patch_statistics(ADD)
    assert (stats['changed_files'], stats['additions'], stats['deletions']) == (1, 2, 0)
    assert paths == {'code.txt'}
    assert patch_statistics(None)[0]['changed_files'] is None
    assert patch_statistics('')[0]['changed_files'] == 0
    with pytest.raises(subprocess.CalledProcessError):
        patch_statistics('not a patch')


def test_binary_and_nul_rename_records():
    output = b'-\t-\tfixture.bin\0' + b'0\t0\t\0old name\0new\tname\0'
    with patch('pqc_bench.export.patch_stats.subprocess.run', return_value=subprocess.CompletedProcess([], 0, stdout=output)):
        stats, paths = patch_statistics('payload')
    assert stats['binary_files'] == 1
    assert stats['changed_files'] == 2
    assert stats['additions'] == stats['deletions'] == 0
    assert paths == {'fixture.bin', 'new\tname'}


def test_shared_paths_are_not_treated_as_independent_whole_pr_files():
    original = {'instance_id': 'x', 'patch': ADD, 'test_patch': ADD}
    row = patch_rows([original], [{'instance_id': 'x'}])[0]
    assert row['shared_gold_test_files'] == 1
    assert row['gold_patch_changed_files'] == row['test_patch_changed_files'] == 1
    assert row['whole_pr_changed_files'] is None
    assert row['whole_pr_source'].startswith('unavailable')
    assert 'whole_pr_source' not in original
    blocks = dict(patch_summary([row]))
    assert dict(blocks['Whole PR / commit'])['Total additions'] is None
    assert dict(blocks['Gold patch'])['Total additions'] == 2


def test_github_pr_totals_remain_independent_from_local_binary_accounting():
    original = {'instance_id': 'x', 'patch': ADD, 'test_patch': '', 'prUrl': 'https://github.com/a/b/pull/1'}
    payload = {'changed_files': 3, 'additions': 7, 'deletions': 4}
    # Only mock the network fetch, keeping the actual local Git calculation.
    with patch('pqc_bench.export.patch_stats.github_statistics', return_value={**payload, 'source': 'GitHub pull API', 'retrieved_at': 'now'}):
        row = patch_rows([original], [{'instance_id': 'x'}], github=True)[0]
    assert row['whole_pr_additions'] == 7
    assert row['gold_patch_additions'] == 2


def test_github_commit_uses_all_file_pages_but_counts_totals_once():
    pages = [{'files': [{'filename': 'a'}], 'stats': {'additions': 10, 'deletions': 4}},
             {'files': [{'filename': 'b'}], 'stats': {'additions': 10, 'deletions': 4}}]
    with patch('pqc_bench.export.patch_stats.subprocess.run', return_value=subprocess.CompletedProcess([], 0, stdout='\n'.join(json.dumps(page) for page in pages))) as run:
        stats = github_statistics({'prUrl': 'https://github.com/a/b/commit/abcdef'})
    assert stats['changed_files'] == 2
    assert stats['additions'] == 10
    assert '--paginate' in run.call_args.args[0]
    assert '--jq' in run.call_args.args[0]


def test_github_failure_is_not_replaced_with_zero():
    with patch('pqc_bench.export.patch_stats.subprocess.run', side_effect=subprocess.CalledProcessError(1, ['gh'])), patch('pqc_bench.export.patch_stats.time.sleep'):
        with pytest.raises(RuntimeError, match='GitHub statistics unavailable'):
            github_statistics({'prUrl': 'https://github.com/a/b/pull/1'})


def test_language_comes_from_patch_when_path_metadata_is_absent():
    from pqc_bench.export import language_of
    for suffix, noisy_label, expected in [('pas', 'Markdown', 'Pascal'), ('rs', 'JSON', 'Rust')]:
        row = {'patch': ADD.replace('code.txt', 'code.' + suffix), 'prPrimaryLanguage': noisy_label}
        assert language_of(row, {}) == expected


def test_final_standard_family_label_is_not_the_predecessor():
    from pqc_bench.export import instance_rows
    rows = instance_rows([{'instance_id': 'Xor-el__CryptoLib4Pascal-115', 'repo': 'x',
                           'patch': ADD.replace('code.txt', 'code.pas')}], {}, {})
    assert rows[0]['pqc_family'] == 'ML-KEM|ML-DSA|SLH-DSA'


def test_transient_github_failure_is_retried():
    payload = {'changed_files': 1, 'additions': 2, 'deletions': 3}
    results = [subprocess.CalledProcessError(1, ['gh']),
               subprocess.CompletedProcess([], 0, stdout=json.dumps(payload))]
    with patch('pqc_bench.export.patch_stats.subprocess.run', side_effect=results) as run, patch('pqc_bench.export.patch_stats.time.sleep'):
        stats = github_statistics({'prUrl': 'https://github.com/a/b/pull/1'})
    assert stats['additions'] == 2
    assert run.call_count == 2


def test_counts_do_not_depend_on_callers_git_subdirectory(tmp_path, monkeypatch):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    nested = tmp_path / 'nested'
    nested.mkdir()
    monkeypatch.chdir(nested)
    stats, paths = patch_statistics(ADD)
    assert stats['changed_files'] == 1
    assert stats['additions'] == 2
    assert paths == {'code.txt'}


def test_saved_github_snapshot_preserves_provenance_and_validates_identity():
    original = {'instance_id': 'x', 'patch': ADD, 'test_patch': '', 'prUrl': 'https://github.com/a/b/pull/1'}
    cache = {'x': {'changed_files': 1, 'additions': 2, 'deletions': 0,
                   'source': 'GitHub pull API', 'url': original['prUrl'], 'retrieved_at': '2026-11-13T00:00:00+00:00'}}
    with patch('pqc_bench.export.patch_stats.github_statistics', side_effect=AssertionError('unexpected network')):
        row = patch_rows([original], [{'instance_id': 'x'}], github_cache=cache)[0]
    assert row['whole_pr_additions'] == row['gold_patch_additions'] == 2
    assert row['whole_pr_retrieved_at_utc'] == cache['x']['retrieved_at']
    assert row['whole_pr_source'].endswith('(saved snapshot)')
    cache['x']['url'] = 'https://github.com/a/b/pull/2'
    with pytest.raises(ValueError, match='Invalid GitHub snapshot'):
        patch_rows([original], [{'instance_id': 'x'}], github_cache=cache)
