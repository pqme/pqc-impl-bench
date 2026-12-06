"""Individual-case evidence must not invent outcomes from aggregate failures."""
import copy
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from pqc_bench.individual_cases import (
    EVENT_PREFIX, PILOT, PILOT_COMMAND, PILOT_PACKAGE,
    collect_events, collect_go, command, compare, fingerprint, phase_result,
    pilot_catalog, validate_catalog, write_new,
)


def catalog(*, uncontrolled=False):
    return {
        'schema_version': 1, 'scope': 'pr_individual_cases', 'instance_id': 'example',
        'base_commit': 'abcdef', 'test_patch_sha256': 'a' * 64,
        'adapter_revision': 'example-v1',
        'cases': [
            {'id': name, 'parent_id': 'p::TestLoop', 'unit': 'vector',
             'native_id': f'p::TestLoop/{name}', 'input_fingerprint': fingerprint(name),
             'reproducibility': 'uncontrolled' if uncontrolled else 'deterministic'}
            for name in ('case-a', 'case-b')
        ],
    }


def events(cat, statuses=('PASSED', 'PASSED')):
    records = [{'event': 'run_start', 'catalog_sha256': fingerprint(cat)}]
    for case, status in zip(cat['cases'], statuses, strict=True):
        if status == 'NOT_RUN':
            continue
        records.append({'event': 'case_start', 'id': case['id']})
        if status != 'STARTED':
            records.append({'event': 'case_result', 'id': case['id'], 'status': status})
    records.append({'event': 'run_end'})
    return '\n'.join(EVENT_PREFIX + json.dumps(record) for record in records) + '\n'


def result(cat, phase, statuses=('PASSED', 'PASSED')):
    return phase_result(cat, phase, events(cat, statuses), int('FAILED' in statuses))


def test_independent_verdicts_and_strict_transitions():
    cat = catalog()
    phases = [phase_result(cat, 'R1', 'compile failed', 1, stage='build'),
              result(cat, 'R2', ('FAILED', 'PASSED')), result(cat, 'R3')]
    report = compare(cat, phases)
    assert report['counts']['R2_FAIL_TO_R3_PASS'] == 1
    assert report['counts']['R2_PASS_TO_R3_PASS'] == 1
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a']
    assert report['integrated'] is False


def test_build_failure_is_not_an_individual_failure():
    cat = catalog()
    r2 = phase_result(cat, 'R2', 'compile failed', 1, stage='build')
    assert r2['counts'] == {'NOT_RUN': 2}
    report = compare(cat, [phase_result(cat, 'R1', '', 1, stage='build'), r2, result(cat, 'R3')])
    assert report['counts']['R2_FAIL_TO_R3_PASS'] == 0
    assert report['counts']['R2_NOT_RUN_TO_R3_PASS'] == 2
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']


def test_setup_failure_preserves_not_run_to_pass_targets():
    cat = catalog()
    r2 = phase_result(cat, 'R2', 'process died', 1, stage='setup')
    report = compare(cat, [phase_result(cat, 'R1', '', 1, stage='build'), r2, result(cat, 'R3')])
    assert report['diagnostic_phases'] == ['R2']
    assert report['counts']['R2_NOT_RUN_TO_R3_PASS'] == 2
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']


def test_skip_and_error_are_not_strict_failures():
    cat = catalog()
    report = compare(cat, [phase_result(cat, 'R1', '', 1, stage='build'),
                           result(cat, 'R2', ('SKIPPED', 'ERROR')), result(cat, 'R3')])
    assert report['counts']['R2_SKIP_TO_R3_PASS'] == 1
    assert report['counts']['R2_ERROR_TO_R3_PASS'] == 1
    assert report['counts']['R2_FAIL_TO_R3_PASS'] == 0
    assert not any(report['grading_targets'].values())


def test_base_passing_status_does_not_filter_not_run_to_pass():
    cat = catalog()
    report = compare(cat, [result(cat, 'R1'),
                           phase_result(cat, 'R2', '', 1, stage='build'), result(cat, 'R3')])
    assert report['counts']['R2_NOT_RUN_TO_R3_PASS'] == 2
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']


def test_reproducibility_is_metadata_not_a_transition_filter():
    cat = catalog(uncontrolled=True)
    report = compare(cat, [phase_result(cat, 'R1', '', 1, stage='build'),
                           result(cat, 'R2', ('FAILED', 'FAILED')), result(cat, 'R3')])
    assert report['counts']['R2_FAIL_TO_R3_PASS'] == 2
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']


def test_unreached_case_is_not_run_to_pass_even_after_an_earlier_failure():
    cat = catalog()
    r2 = result(cat, 'R2', ('FAILED', 'NOT_RUN'))
    assert r2['cases']['case-b']['status'] == 'NOT_RUN'
    report = compare(cat, [phase_result(cat, 'R1', '', 1, stage='build'), r2, result(cat, 'R3')])
    assert report['counts']['R2_FAIL_TO_R3_PASS'] == 1  # observed, but not a complete run
    assert report['diagnostic_phases'] == ['R2']
    assert report['counts']['R2_NOT_RUN_TO_R3_PASS'] == 1
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']


def test_started_case_without_result_is_error_not_failure():
    cat = catalog()
    results, errors = collect_events(cat, events(cat, ('STARTED', 'NOT_RUN')))
    assert results['case-a']['status'] == 'ERROR'
    assert results['case-b']['status'] == 'NOT_RUN'
    assert not errors


@pytest.mark.parametrize('alter', [
    lambda log: log.replace('case-a', 'unknown'),
    lambda log: log + EVENT_PREFIX + '{invalid\n',
    lambda log: log.replace('"event": "run_end"', '"event": "run_start"'),
    lambda log: log[:log.rfind(EVENT_PREFIX)],
    lambda log: log.replace('"event": "case_start"', '"event": "case_result"'),
])
def test_malformed_unknown_and_truncated_event_streams_fail_closed(alter):
    cat = catalog()
    res = phase_result(cat, 'R3', alter(events(cat)), 0)
    assert res['errors']
    assert res['state'] == 'INCOMPLETE'


def test_duplicate_result_cannot_overwrite_failure_with_pass():
    cat = catalog()
    log = events(cat, ('FAILED', 'PASSED'))
    pos = log.index(EVENT_PREFIX + '{"event": "run_end"}')
    duplicate = EVENT_PREFIX + json.dumps({'event': 'case_result', 'id': 'case-a', 'status': 'PASSED'}) + '\n'
    results, errors = collect_events(cat, log[:pos] + duplicate + log[pos:])
    assert results['case-a']['status'] == 'FAILED'
    assert any('unique start' in error for error in errors)


def test_different_catalog_and_missing_phases_rejected():
    cat = catalog()
    phases = [result(cat, phase) for phase in ('R1', 'R2', 'R3')]
    changed = copy.deepcopy(cat)
    changed['cases'][0]['input_fingerprint'] = 'b' * 64
    with pytest.raises(ValueError, match='different catalog'):
        compare(changed, phases)
    with pytest.raises(ValueError, match='requires R1'):
        compare(cat, phases[1:])
    with pytest.raises(ValueError, match='duplicate phase'):
        compare(cat, [phases[0]] * 3)


def test_no_assertions_duplicate_ids_or_duplicate_native_mapping_in_catalog():
    cat = catalog()
    cat['cases'][0]['unit'] = 'assertion'
    with pytest.raises(ValueError, match='not individual cases'):
        validate_catalog(cat)
    cat = catalog()
    cat['cases'].append(copy.deepcopy(cat['cases'][0]))
    with pytest.raises(ValueError, match='duplicate case'):
        validate_catalog(cat)
    cat = catalog()
    cat['cases'][1]['native_id'] = cat['cases'][0]['native_id']
    with pytest.raises(ValueError, match='duplicate native'):
        validate_catalog(cat)


def go_event(action, test=None):
    ev = {'Action': action, 'Package': 'p'}
    if test:
        ev['Test'] = test
    return json.dumps(ev) + '\n'


def go_log():
    return (go_event('run', 'TestLoop') + go_event('run', 'TestLoop/case-a')
            + go_event('fail', 'TestLoop/case-a') + go_event('run', 'TestLoop/case-b')
            + go_event('pass', 'TestLoop/case-b') + go_event('fail', 'TestLoop') + go_event('fail'))


def test_go_parent_failure_is_not_a_second_case_or_failure_of_every_child():
    res = phase_result(catalog(), 'R2', go_log(), 1, adapter='go')
    assert res['state'] == 'COMPLETE'
    assert res['counts'] == {'FAILED': 1, 'PASSED': 1}
    assert not res['errors']


def test_go_childless_failed_parent_is_not_expanded_into_case_failures():
    log = go_event('run', 'TestLoop') + go_event('fail', 'TestLoop') + go_event('fail')
    cases, errors = collect_go(catalog(), log)
    assert {case['status'] for case in cases.values()} == {'NOT_RUN'}
    assert errors


def test_go_unlisted_leaf_duplicate_and_truncated_logs_are_errors():
    cat = catalog()
    for log in (go_log() + go_event('pass', 'TestLoop/extra'),
                go_log() + go_event('pass', 'TestLoop/case-a'),
                go_log().rsplit('\n', 2)[0]):
        assert collect_go(cat, log)[1]


def test_pilot_discovery_keeps_only_explicit_vector_leaves():
    parent = PILOT_PACKAGE + '::TestACVP/Keygen/TgID_3'
    row = {'instance_id': PILOT, 'base_commit': 'abc', 'test_patch': 'frozen',
           'pqc_bench': {'execution': {'test_command': PILOT_COMMAND}},
           'FAIL_TO_PASS': [parent, parent + '/TcID_21'], 'PASS_TO_PASS': []}
    cat = pilot_catalog(row)
    assert len(cat['cases']) == 1
    assert 'status' not in cat['cases'][0]
    row['FAIL_TO_PASS'].append(parent + '/unexpected')
    with pytest.raises(ValueError, match='unexpected selected leaf'):
        pilot_catalog(row)


def test_timeout_cannot_produce_a_complete_run():
    cat = catalog()
    res = phase_result(cat, 'R3', events(cat), None, timed_out=True)
    assert res['state'] == 'TIMED_OUT'
    assert res['errors']


def test_command_timeout_keeps_partial_output():
    with patch('pqc_bench.individual_cases.subprocess.run',
               side_effect=subprocess.TimeoutExpired(['test'], 1, output=b'partial\n')):
        assert command(['test'], 1) == (None, 'partial\n', True)


def test_outputs_cannot_overwrite_dataset_or_existing_evidence(tmp_path):
    with pytest.raises(ValueError, match='not a dataset'):
        write_new(tmp_path / 'instances.jsonl', {})
    output = tmp_path / 'R3.json'
    write_new(output, {'original': True})
    with pytest.raises(FileExistsError):
        write_new(output, {})
    assert json.loads(output.read_text()) == {'original': True}


def test_cli_collection_and_comparison_round_trip(tmp_path):
    cat = catalog()
    catalog_path = tmp_path / 'catalog.json'
    catalog_path.write_text(json.dumps(cat))
    outputs = []
    for phase in ('R1', 'R2', 'R3'):
        log = tmp_path / (phase + '.log')
        log.write_text(events(cat, ('FAILED', 'PASSED') if phase != 'R3' else ('PASSED', 'PASSED')))
        output = tmp_path / (phase + '.json')
        subprocess.run([sys.executable, '-m', 'pqc_bench.individual_cases', 'collect',
                        '--catalog', str(catalog_path), '--phase', phase, '--log', str(log),
                        '--exit-code', '0' if phase == 'R3' else '1', '--output', str(output)], check=True)
        outputs.append(str(output))
    comparison = tmp_path / 'comparison.json'
    subprocess.run([sys.executable, '-m', 'pqc_bench.individual_cases', 'compare',
                    '--catalog', str(catalog_path), '--phases', *outputs,
                    '--output', str(comparison)], check=True)
    assert json.loads(comparison.read_text())['grading_targets']['FAIL_TO_PASS'] == ['case-a']


def test_fixed_seed_trials_must_record_seed():
    cat = catalog()
    cat['cases'][0]['reproducibility'] = 'fixed_seed'
    with pytest.raises(ValueError, match='record their seed'):
        validate_catalog(cat)
    cat['cases'][0]['seed'] = 'repeatable-seed-123'
    validate_catalog(cat)


def test_successful_setup_cannot_be_imported_as_build_failure():
    with pytest.raises(ValueError, match='successful setup/build'):
        phase_result(catalog(), 'R2', '', 0, stage='build')


def test_inconsistent_phase_file_is_rejected():
    cat = catalog()
    phases = [result(cat, phase) for phase in ('R1', 'R2', 'R3')]
    phases[1]['state'] = 'BUILD_ERROR'
    with pytest.raises(ValueError, match='failure cannot contain'):
        compare(cat, phases)
    phases[1] = result(cat, 'R2')
    phases[1]['counts'] = {'PASSED': 99}
    with pytest.raises(ValueError, match='counts disagree'):
        compare(cat, phases)


def test_regressions_and_environment_mismatch_remain_diagnostics():
    cat = catalog()
    phases = [phase_result(cat, 'R1', '', 1, stage='build'),
              result(cat, 'R2', ('FAILED', 'PASSED')),
              result(cat, 'R3', ('PASSED', 'FAILED'))]
    report = compare(cat, phases)
    assert report['counts']['R2_PASS_TO_R3_FAIL'] == 1
    assert report['diagnostic_reasons']
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a']
    phases[2] = result(cat, 'R3')
    phases[2]['provenance']['image_id'] = 'a different base image'
    assert compare(cat, phases)['diagnostic_reasons']
    assert compare(cat, phases)['grading_targets']['FAIL_TO_PASS'] == ['case-a']


def test_go_duplicate_failure_then_pass_retains_failure():
    cases, errors = collect_go(catalog(), go_log() + go_event('pass', 'TestLoop/case-a'))
    assert cases['case-a']['status'] == 'FAILED'
    assert errors


def test_consolidated_overlay_preserves_assertions_and_group_setup():
    from pqc_bench.individual_cases import OVERLAY
    diff = OVERLAY.read_text().splitlines()
    removed = [line[1:].strip() for line in diff if line.startswith('-') and not line.startswith('---')]
    added = [line[1:].strip() for line in diff if line.startswith('+') and not line.startswith('+++')]
    scaffolding = {'"fmt"', '})',
                   't.Run(fmt.Sprintf("TgID_%d/TcID_%d", group.TgID, test.TcID), func(t *testing.T) {'}
    assert removed == [line for line in added if line not in scaffolding]
    assert sum(line.startswith('t.Run(') for line in added) == 3


def test_frozen_evidence_is_reproducible_without_rerunning_crypto():
    from pqc_bench.individual_cases import BENCH, read_json, text_hash
    root = BENCH / 'experiments/individual_cases/evidence'
    for name, count in [('circl470-20261111', 180), ('circl512-20261111', 31)]:
        path = root / name
        cat = read_json(path / 'catalog.json')
        assert len(validate_catalog(cat)) == count
        phases = [read_json(path / (phase + '.json')) for phase in ('R1', 'R2', 'R3')]
        for phase in phases:
            log = (path / (phase['phase'] + '.log')).read_text()
            assert text_hash(log) == phase['log_sha256']
            if phase['state'] in {'COMPLETE', 'INCOMPLETE'}:
                cases, errors = collect_go(cat, log)
                assert cases == phase['cases']
                assert set(errors) <= set(phase['errors'])
        # Archived comparisons retain their historical naming and inclusion policy.
        current = compare(cat, phases)
        historical = read_json(path / 'comparison.json')
        assert current['phase_fingerprints'] == historical['phase_fingerprints']
        assert current['counts']['R2_NOT_RUN_TO_R3_PASS'] == count
        assert len(current['grading_targets']['FAIL_TO_PASS']) == count
        assert phases[2]['counts'] == {'PASSED': count}
    path = root / 'circl470-negative-control-20261111'
    cat = read_json(path / 'catalog.json')
    negative = read_json(path / 'R3.json')
    assert negative['catalog_sha256'] == fingerprint(cat)
    assert text_hash((path / 'R3.log').read_text()) == negative['log_sha256']
    assert negative['counts'] == {'PASSED': 179, 'FAILED': 1}
    assert collect_go(cat, (path / 'R3.log').read_text())[0] == negative['cases']
    assert 'negative control' in (path / 'injection.patch').read_text()


def test_observed_r2_failure_is_still_f2p_if_pr_strengthens_a_base_passing_test():
    cat = catalog()
    report = compare(cat, [result(cat, 'R1'), result(cat, 'R2', ('FAILED', 'PASSED')),
                           result(cat, 'R3')])
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a']
    assert report['counts']['R2_NOT_RUN_TO_R3_PASS'] == 0


def test_timeout_reason_is_retained_without_filtering_not_run_to_pass():
    cat = catalog()
    r2 = phase_result(cat, 'R2', 'timeout', None, stage='build', timed_out=True)
    report = compare(cat, [result(cat, 'R1'), r2, result(cat, 'R3')])
    assert report['phase_states']['R2'] == 'TIMED_OUT'
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-a', 'case-b']
    assert report['r2_not_run_reasons'] == {
        'case-a': 'build did not complete', 'case-b': 'build did not complete'}


def test_unexecuted_in_both_phases_stays_inconclusive():
    cat = catalog()
    report = compare(cat, [phase_result(cat, p, '', 1, stage='build')
                           for p in ('R1', 'R2', 'R3')])
    assert report['counts']['INCONCLUSIVE'] == 2
    assert not any(report['grading_targets'].values())


@pytest.mark.parametrize('phase', ['R2', 'R3'])
@pytest.mark.parametrize('corruption', ['wrong_catalog', 'contradictory_result', 'missing_stream', 'malformed'])
def test_corrupted_case_evidence_cannot_create_grading_targets(phase, corruption):
    cat = catalog()
    log = events(cat)
    if corruption == 'wrong_catalog':
        log = log.replace(fingerprint(cat), 'invalid-' + fingerprint(cat))
    elif corruption == 'contradictory_result':
        extra = EVENT_PREFIX + json.dumps({'event': 'case_result', 'id': 'case-a',
                                          'status': 'FAILED'}) + '\n'
        pos = log.rfind(EVENT_PREFIX)
        log = log[:pos] + extra + log[pos:]
    elif corruption == 'missing_stream':
        log = 'process died'
    else:
        log = EVENT_PREFIX + '{bad json}\n' + log
    phases = [result(cat, 'R1'), result(cat, 'R2', ('FAILED', 'PASSED')), result(cat, 'R3')]
    phases[('R1', 'R2', 'R3').index(phase)] = phase_result(cat, phase, log, 1)
    with pytest.raises(ValueError, match=f'{phase} has invalid case evidence'):
        compare(cat, phases)


def test_valid_interrupted_stream_preserves_not_run_targets():
    cat = catalog()
    # The run started with the right catalog, but timed out before reaching case-b.
    log = events(cat, ('STARTED', 'NOT_RUN'))
    log = log[:log.rfind(EVENT_PREFIX)]
    r2 = phase_result(cat, 'R2', log, None, timed_out=True)
    report = compare(cat, [result(cat, 'R1'), r2, result(cat, 'R3')])
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-b']
    assert report['categories']['R2_ERROR_TO_R3_PASS'] == ['case-a']


def test_build_timeout_replays_with_original_execution_stage():
    from pqc_bench.individual_case_report import summarize
    cat = catalog()
    cat['source_files'] = {}
    log = 'build timed out'
    r2 = phase_result(cat, 'R2', log, None, stage='build', timed_out=True)
    mapping = {case['id']: {'algorithm': 'example', 'operation': 'keyGen', 'group': {}}
               for case in cat['cases']}
    report = summarize(cat, r2, log, mapping, 'build timeout')
    assert report['counts']['NOT_RUN'] == 2
    assert report['state'] == 'TIMED_OUT'


@pytest.mark.parametrize('phase', ['R2', 'R3'])
def test_contradictory_go_results_cannot_create_grading_targets(phase):
    cat = catalog()
    records = []
    for case in cat['cases']:
        test = 'TestLoop/' + case['id']
        records += [{'Package': 'p', 'Test': test, 'Action': action}
                    for action in ('run', 'pass')]
    records += [{'Package': 'p', 'Test': 'TestLoop/case-a', 'Action': 'fail'},
                {'Package': 'p', 'Action': 'fail'}]
    log = '\n'.join(json.dumps(record) for record in records)
    phases = [result(cat, 'R1'), result(cat, 'R2'), result(cat, 'R3')]
    phases[('R1', 'R2', 'R3').index(phase)] = phase_result(cat, phase, log, 1, adapter='go')
    with pytest.raises(ValueError, match='duplicate terminal event'):
        compare(cat, phases)


@pytest.mark.parametrize('adapter', ['events', 'go'])
def test_timeout_without_a_test_stream_does_not_prove_not_run(adapter):
    cat = catalog()
    r2 = phase_result(cat, 'R2', '', None, adapter=adapter, timed_out=True)
    with pytest.raises(ValueError, match='invalid case evidence'):
        compare(cat, [result(cat, 'R1'), r2, result(cat, 'R3')])


def test_interrupted_go_leaf_stream_preserves_not_run_targets():
    cat = catalog()
    log = json.dumps({'Package': 'p', 'Test': 'TestLoop/case-a', 'Action': 'run'})
    r2 = phase_result(cat, 'R2', log, None, adapter='go', timed_out=True)
    report = compare(cat, [result(cat, 'R1'), r2, result(cat, 'R3')])
    assert report['grading_targets']['FAIL_TO_PASS'] == ['case-b']
    assert report['categories']['R2_ERROR_TO_R3_PASS'] == ['case-a']
