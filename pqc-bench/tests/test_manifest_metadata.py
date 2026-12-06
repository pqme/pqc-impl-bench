"""Published metadata omits run diagnostics without changing targets or patches."""
import copy
import json
import pytest

from pqc_bench.manifest import promote
from pqc_bench.report import categorize


def test_promotion_includes_every_not_run_to_pass_case(tmp_path):
    categories = categorize({}, {'new': 'PASSED', 'existing': 'PASSED'},
                            {'existing': 'PASSED'})
    summary = {
        'valid': True,
        'categories': categories,
        'counts': {k: len(v) for k, v in categories.items()},
        'r1_count': 1, 'r2_count': 0, 'r3_count': 2,
    }
    original = copy.deepcopy(summary)
    path = tmp_path / 'instances.jsonl'
    promote({'instance_id': 'example__repo-1'}, summary, 'fix\n', 'test\n',
            'pytest', 'generic', manifest=path)
    row = json.loads(path.read_text())
    assert row['FAIL_TO_PASS'] == ['existing', 'new']
    assert not {'r1_count', 'r2_count', 'r3_count'} & row['pqc_bench'].keys()
    assert row['pqc_bench']['categories']['R2_NOT_RUN_TO_R3_PASS'] == ['existing', 'new']
    for key in ('counts', 'categories'):
        assert not {'ONLY_IN_R3_COLLATERAL', 'ONLY_IN_R3_FAILED', 'ONLY_IN_R2'} & row['pqc_bench'][key].keys()
        assert {'ONLY_IN_R3_FAILED', 'ONLY_IN_R2'} <= summary[key].keys()
    assert summary == original


def test_public_metadata_omits_flags_but_preserves_frozen_split(tmp_path):
    from unittest.mock import patch
    from pqc_bench.patching import build_patches
    from pqc_bench.recipes import Recipe

    categories = categorize({}, {'new': 'PASSED'})
    summary = {
        'valid': True, 'remark': 'Internal validation explanation',
        'categories': categories, 'counts': {k: len(v) for k, v in categories.items()},
        'r1_count': None, 'r2_count': 0, 'r3_count': 1,
    }
    base_image = 'ghcr.io/example/benchmark:build@sha256:' + 'a' * 64
    execution = {'test_command': 'cargo test', 'skip_r1': True,
                 'base_image': base_image}
    path = tmp_path / 'instances.jsonl'
    promote({'instance_id': 'example__repo-1'}, summary, 'fix\n', 'test\n',
            'cargo', 'rust', manifest=path, execution=execution)
    row = json.loads(path.read_text())
    pb = row['pqc_bench']
    assert 'valid' not in pb and 'remark' not in pb
    assert 'skip_r1' not in pb['execution']
    assert 'ghcr_image' not in pb['execution']
    assert pb['execution']['base_image'] == base_image
    assert not {'r1_count', 'r2_count', 'r3_count'} & pb.keys()
    assert summary['r1_count'] is None
    assert summary['r2_count'] == 0 and summary['r3_count'] == 1
    assert summary['valid'] is True and summary['remark']
    assert execution['skip_r1'] is True
    assert execution['base_image'] == base_image
    recipe = Recipe(base_image='rust:slim', system_packages=(), build_commands=(),
                    test_command='cargo test', language='rust')
    with patch.dict('pqc_bench.patching._BUILDERS', {'rust': lambda *_: ('rebuilt', 'tests')}):
        assert build_patches(row, recipe) == ('fix\n', 'test\n')
        pb['valid'] = False
        assert build_patches(row, recipe) == ('rebuilt', 'tests')
        row['pqc_bench'] = {'validated_at': 'incomplete record'}
        assert build_patches(row, recipe) == ('rebuilt', 'tests')


def test_invalid_report_cannot_be_promoted(tmp_path):
    import pytest
    path = tmp_path / 'instances.jsonl'
    with pytest.raises(ValueError, match='invalid validation report'):
        promote({'instance_id': 'example__repo-1'}, {'valid': False},
                'fix', 'test', 'pytest', 'generic', manifest=path)
    assert not path.exists()


def test_transition_names_preserve_grading_targets(tmp_path):
    categories = categorize(
        {'flipped': 'FAILED', 'skipped': 'SKIPPED', 'stable': 'PASSED'},
        {'flipped': 'PASSED', 'skipped': 'PASSED', 'stable': 'PASSED',
         'enabled': 'PASSED'},
    )
    summary = {'valid': True, 'categories': categories,
               'counts': {k: len(v) for k, v in categories.items()}}
    original = copy.deepcopy(summary)
    path = tmp_path / 'instances.jsonl'
    promote({'instance_id': 'example__repo-1'}, summary, 'fix', 'test',
            'pytest', 'generic', manifest=path)
    row = json.loads(path.read_text())
    assert row['FAIL_TO_PASS'] == ['flipped', 'enabled']
    assert row['PASS_TO_PASS'] == ['stable']
    for key in ('counts', 'categories'):
        assert not {'FAIL_TO_PASS', 'PASS_TO_PASS'} & row['pqc_bench'][key].keys()
    assert row['pqc_bench']['counts']['R2_FAIL_TO_R3_PASS'] == 1
    assert row['pqc_bench']['counts']['R2_PASS_TO_R3_PASS'] == 1
    assert summary == original


@pytest.mark.parametrize('legacy', ['FAIL_TO_PASS', 'R2_NONPASS_TO_R3_PASS'])
def test_legacy_nonpass_cannot_promote_skipped_or_error_cases(tmp_path, legacy):
    categories = {legacy: ['skipped', 'error'], 'PASS_TO_PASS': [], 'ONLY_IN_R3': []}
    summary = {'valid': True, 'categories': categories,
               'counts': {k: len(v) for k, v in categories.items()}}
    path = tmp_path / 'instances.jsonl'
    with pytest.raises(ValueError, match='original R2/R3 outcomes'):
        promote({'instance_id': 'example__repo-1'}, summary, 'fix', 'tests',
                'pytest', 'generic', manifest=path)
    assert not path.exists()
    # Rebuilding from the evidence keeps non-failures out of grading targets.
    cats = categorize({'skipped': 'SKIPPED', 'error': 'ERROR'},
                      {'skipped': 'PASSED', 'error': 'PASSED'})
    assert cats['R2_FAIL_TO_R3_PASS'] == []
    assert cats['R2_SKIP_TO_R3_PASS'] == ['skipped']
    assert cats['R2_ERROR_TO_R3_PASS'] == ['error']
