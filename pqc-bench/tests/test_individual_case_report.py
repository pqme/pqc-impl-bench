"""Grouped PR results retain observed leaf outcomes and fixture identity."""
import copy
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from pqc_bench.individual_cases import CONSOLIDATED, fingerprint, read_json
from pqc_bench.individual_case_report import fixture_groups, markdown, summarize

BASE = Path(__file__).resolve().parents[1] / 'experiments/individual_cases'
EXAMPLE = BASE / 'examples/circl470-grouped-20261113'


def inputs(name='failure-control'):
    directory = BASE / 'evidence' / (
        'circl470-negative-control-20261111' if name == 'failure-control' else 'circl470-20261111')
    phase = 'R2' if name == 'test-only' else 'R3'
    cat, result = read_json(directory / 'catalog.json'), read_json(directory / f'{phase}.json')
    saved = read_json(EXAMPLE / name / 'report.json')
    mapping = {c['id']: {k: c[k] for k in ('fixture', 'algorithm', 'mode', 'revision',
                                         'operation', 'group', 'tcId')} for c in saved['cases']}
    return cat, result, (directory / f'{phase}.log').read_text(), mapping, saved


@pytest.mark.parametrize('name,passed,failed,not_run', [
    ('reference', 180, 0, 0), ('failure-control', 179, 1, 0), ('test-only', 0, 0, 180),
])
def test_saved_examples_replay_exact_leaf_results(name, passed, failed, not_run):
    cat, result, log, mapping, saved = inputs(name)
    report = summarize(cat, result, log, mapping, saved['label'])
    assert report == saved
    assert markdown(report) == (EXAMPLE / name / 'report.md').read_text()
    assert report['counts'] == {'total': 180, 'PASSED': passed, 'FAILED': failed,
                                'NOT_RUN': not_run, 'SKIPPED': 0, 'ERROR': 0}
    assert len(report['groups']) == 9
    assert len(report['cases']) == 180
    assert sum(g['counts']['total'] for g in report['groups']) == 180
    assert {g['operation']: g['counts']['total'] for g in report['operations']} == {
        'keyGen': 75, 'encapsulation': 75, 'decapsulation': 30}
    if failed:
        group = next(g for g in report['groups'] if g['mode'] == 'keyGen' and g['tgId'] == 1)
        assert group['counts']['FAILED'] == 1
        assert group['counts']['PASSED'] == 24
        assert all(g['counts']['FAILED'] == 0 for g in report['groups'] if g is not group)
        case = next(c for c in report['cases'] if c['status'] == 'FAILED')
        assert 'individual-case collector negative control' in case['failure_output']
        assert report['provenance']['execution'] == 'negative_control'


@pytest.mark.parametrize('change', ['catalog', 'log', 'verdict', 'missing_case', 'extra_case', 'counts'])
def test_mismatched_or_invented_evidence_is_rejected(change):
    cat, result, log, mapping, saved = inputs()
    if change == 'catalog':
        cat['adapter_revision'] += '-different'
    elif change == 'log':
        log += 'extra text'
    elif change == 'verdict':
        next(c for c in result['cases'].values() if c['status'] == 'FAILED')['status'] = 'PASSED'
    elif change == 'missing_case':
        mapping.pop(next(iter(mapping)))
    elif change == 'extra_case':
        result['cases']['parent-suite'] = {'status': 'PASSED'}
    else:
        result['counts']['PASSED'] += 1
    with pytest.raises(ValueError):
        summarize(cat, result, log, mapping, saved['label'])


def test_fixture_adapter_checks_bytes_and_case_identity(tmp_path):
    cat = {'schema_version': 1, 'scope': 'pr_individual_cases', 'instance_id': CONSOLIDATED,
           'base_commit': 'abcdef', 'test_patch_sha256': 'a' * 64, 'adapter_revision': 'test',
           'cases': [], 'source_files': {}}
    for mode in ('keyGen', 'encapDecap'):
        group = {'tgId': 1, 'testType': 'AFT', 'parameterSet': 'ML-KEM-512'}
        if mode == 'encapDecap':
            group['function'] = 'encapsulation'
        case, expected = {'tcId': 1, 'input': '01'}, {'tcId': 1, 'output': '02'}
        prompt = {'algorithm': 'ML-KEM', 'mode': mode, 'revision': 'FIPS203',
                  'testGroups': [{**group, 'tests': [case]}]}
        answers = {'testGroups': [{'tgId': 1, 'tests': [expected]}]}
        for name, obj in [('prompt', prompt), ('expectedResults', answers)]:
            path = f'kem/mlkem/testdata/ML-KEM-{mode}-FIPS203/{name}.json.gz'
            data = gzip.compress(json.dumps(obj).encode())
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_bytes(data)
            cat['source_files'][path] = hashlib.sha256(data).hexdigest()
        cat['cases'].append({'id': f'{CONSOLIDATED}::TestACVP/{mode}/TgID_1/TcID_1',
                             'parent_id': mode, 'unit': 'vector', 'reproducibility': 'deterministic',
                             'input_fingerprint': fingerprint([group, case, expected])})
    mapping = fixture_groups(cat, tmp_path)
    assert {m['operation'] for m in mapping.values()} == {'keyGen', 'encapsulation'}
    assert len(mapping) == 2  # identical tgId/tcId in different modes must not collide
    changed = copy.deepcopy(cat)
    changed['cases'][0]['input_fingerprint'] = 'b' * 64
    with pytest.raises(ValueError, match='case fingerprint'):
        fixture_groups(changed, tmp_path)
    path = next(iter(cat['source_files']))
    (tmp_path / path).write_bytes(b'changed fixture')
    with pytest.raises(ValueError, match='fixture fingerprint'):
        fixture_groups(cat, tmp_path)
