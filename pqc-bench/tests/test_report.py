"""R2/R3 transitions distinguish observed failures from unexecuted cases."""
import json
from pathlib import Path

import pytest

from pqc_bench.report import (
    categorize, normalize_transition_names, not_run_to_pass_targets,
    validate, validate_broad, write_report,
)


def test_exact_transitions_do_not_treat_skips_or_errors_as_failures():
    r2 = dict(fail='FAILED', stable='PASSED', broken='FAILED', regression='PASSED',
              skipped='SKIPPED', error='ERROR', explicit='NOT_RUN', missing='FAILED')
    r3 = dict(fail='PASSED', stable='PASSED', broken='FAILED', regression='FAILED',
              skipped='PASSED', error='PASSED', explicit='PASSED', absent='PASSED')
    cats = categorize(r2, r3)
    assert cats['R2_FAIL_TO_R3_PASS'] == ['fail']
    assert cats['R2_NOT_RUN_TO_R3_PASS'] == ['absent', 'explicit']
    assert cats['R2_PASS_TO_R3_PASS'] == ['stable']
    assert cats['R2_FAIL_TO_R3_FAIL'] == ['broken']
    assert cats['R2_PASS_TO_R3_FAIL'] == ['regression']
    assert cats['R2_SKIP_TO_R3_PASS'] == ['skipped']
    assert cats['R2_ERROR_TO_R3_PASS'] == ['error']
    assert cats['ONLY_IN_R2'] == ['missing']
    assert len(set().union(*map(set, cats.values()))) == sum(map(len, cats.values()))


@pytest.mark.parametrize('r1', [None, {}, {'old': 'PASSED'}])
def test_all_not_run_to_pass_cases_count_regardless_of_r1(r1, tmp_path):
    r3 = {'new': 'PASSED', 'old': 'PASSED'}
    cats = categorize({}, r3, r1)
    assert not_run_to_pass_targets(cats) == ['new', 'old']
    valid, error, remark = validate(r1, {}, r3, cats)
    assert valid, error
    report = write_report({'instance_id': 'example', 'repo': 'a/b', 'number': 1,
                           'base_commit': 'a' * 40}, r1, {}, r3, cats,
                          valid, error, tmp_path, remark)
    assert 'target_review_required' not in report
    assert json.loads((tmp_path / 'report.json').read_text())['valid']


def test_unexecuted_case_that_fails_in_r3_is_not_a_target():
    cats = categorize({}, {'broken': 'FAILED'})
    assert not not_run_to_pass_targets(cats)
    assert cats['ONLY_IN_R3_FAILED'] == ['broken']
    assert not validate({}, {}, {'broken': 'FAILED'}, cats)[0]


def test_manifest_target_union_matches_saved_phase_outcomes():
    root = Path(__file__).resolve().parents[1]
    for name in ('instances.jsonl', 'instances.direct_pqc.implementations.nist_standard.jsonl'):
        with (root / name).open() as stream:
            for line in stream:
                row = json.loads(line)
                from pqc_bench.individual_adapters.grading import load_reference
                reference, _ = load_reference(row)
                cats = reference['categories']
                assert row['FAIL_TO_PASS'] == cats['R2_FAIL_TO_R3_PASS'] + cats['R2_NOT_RUN_TO_R3_PASS']
                assert row['PASS_TO_PASS'] == cats['R2_PASS_TO_R3_PASS']
                for key, ids in row['pqc_bench']['categories'].items():
                    assert ids == cats[key]
                    assert row['pqc_bench']['counts'][key] == len(ids)



@pytest.mark.parametrize('status', ['FAILED', 'ERROR', 'SKIPPED', 'NOT_RUN'])
def test_regressions_still_invalidate_gold(status):
    r2, r3 = {'a': 'PASSED'}, {'a': status}
    valid, error, _ = validate(None, r2, r3, categorize(r2, r3))
    assert not valid and 'regressed' in error
    assert not validate_broad(None, r2, r3, categorize(r2, r3))[0]


def test_broad_suite_does_not_require_a_new_target():
    r2 = {'a': 'PASSED'}
    assert validate_broad(None, r2, r2, categorize(r2, r2))[0]
    assert validate_broad({'a': 'PASSED'}, {}, r2, categorize({}, r2))[0]


def test_broad_disappearing_test_is_rejected():
    r2, r3 = {'old': 'PASSED'}, {'new': 'PASSED'}
    valid, error, _ = validate_broad(None, r2, r3, categorize(r2, r3))
    assert not valid and 'disappear' in error


@pytest.mark.parametrize('old,new', [
    ('ONLY_IN_R3', 'R2_NOT_RUN_TO_R3_PASS'),
    ('PASS_TO_PASS', 'R2_PASS_TO_R3_PASS'),
])
def test_legacy_aliases_are_read_without_mutating_evidence(old, new):
    historical = {old: ['a']}
    assert normalize_transition_names(historical) == {new: ['a']}
    assert historical == {old: ['a']}
    with pytest.raises(ValueError, match='Conflicting transition fields'):
        normalize_transition_names({old: ['a'], new: ['b']})


@pytest.mark.parametrize('old,new', [
    ('FAIL_TO_PASS', 'R2_FAIL_TO_R3_PASS'),
    ('R2_NONPASS_TO_R3_PASS', 'R2_FAIL_TO_R3_PASS'),
    ('FAIL_TO_FAIL', 'R2_FAIL_TO_R3_FAIL'),
    ('PASS_TO_FAIL', 'R2_PASS_TO_R3_FAIL'),
])
@pytest.mark.parametrize('value', [['a'], 1])
def test_ambiguous_legacy_transitions_require_original_outcomes(old, new, value):
    historical = {old: value}
    with pytest.raises(ValueError, match='Ambiguous legacy transition'):
        normalize_transition_names(historical)
    assert historical == {old: value}
    # A second name does not make ambiguous evidence trustworthy.
    with pytest.raises(ValueError, match='Ambiguous legacy transition'):
        normalize_transition_names({old: value, new: value})
    empty = [] if isinstance(value, list) else 0
    assert normalize_transition_names({old: empty}) == {new: empty}
