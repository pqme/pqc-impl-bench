"""Reference-bound scoring cannot shrink or regenerate targets from a candidate."""
import copy
import json
from pathlib import Path
import tarfile

import pytest

from pqc_bench.individual_adapters.grading import active_bundles, load_reference, score
from pqc_bench.individual_cases import fingerprint, phase_result, text_hash
from pqc_bench.manifest import promote

ROOT = Path(__file__).resolve().parents[1]
IDS = sorted(active_bundles())


@pytest.fixture(scope='module')
def rows():
    with (ROOT / 'instances.jsonl').open() as stream:
        return {r['instance_id']: r for r in map(json.loads, stream)}


@pytest.fixture(scope='module')
def reference_runs(tmp_path_factory, rows):
    root = tmp_path_factory.mktemp('grading-reference')
    by_archive = {}
    for iid, row in rows.items():
        ref, _ = load_reference(row)
        by_archive.setdefault(ref['source']['archive'], []).append((iid, ref['source']['prefix']))
    for archive, instances in by_archive.items():
        with tarfile.open(ROOT / archive) as source:
            for iid, prefix in instances:
                directory = root / iid
                directory.mkdir()
                for name in ['catalog.json', 'reporting.patch'] + [p + ext for p in ('R1', 'R2', 'R3') for ext in ('.json', '.log')]:
                    (directory / name).write_bytes(source.extractfile(prefix + name).read())
    return root


@pytest.mark.parametrize('iid', IDS)
def test_all_gold_runs_pass_the_frozen_individual_targets(iid, rows, reference_runs):
    report = score(rows[iid], reference_runs / iid)
    assert report['resolved'] and report['status'] == 'VALID'
    assert report['targets']['FAIL_TO_PASS']['total'] == len(rows[iid]['FAIL_TO_PASS'])
    assert report['targets']['FAIL_TO_PASS']['pass_rate'] == 1
    assert report['targets']['PASS_TO_PASS']['total'] == 0
    assert report['implementation'] == 'gold'
    if iid == 'orion-rs__orion-654':
        assert report['counts']['SKIPPED'] == 279
        assert report['targets']['FAIL_TO_PASS']['total'] == 336
        assert sum(case['grading_target'] is None for case in report['cases']) == 279


@pytest.fixture
def candidate(tmp_path, rows, reference_runs):
    row = rows['vlang__v-26711']
    reference = reference_runs / row['instance_id']
    for name in ('catalog.json', 'reporting.patch'):
        (tmp_path / name).write_bytes((reference / name).read_bytes())
    catalog = json.loads((tmp_path / 'catalog.json').read_text())
    provenance = json.loads((reference / 'R3.json').read_text())['provenance']
    provenance.update(implementation='candidate', implementation_patch_sha256=text_hash('model patch'))
    return row, catalog, provenance, tmp_path


def record(candidate, statuses, *, stage='test', corrupted=False):
    row, catalog, provenance, directory = candidate
    events = [dict(event='run_start', catalog_sha256=fingerprint(catalog))]
    for case, status in zip(catalog['cases'], statuses, strict=True):
        if status == 'NOT_RUN':
            continue
        events.extend([dict(event='case_start', id=case['id']),
                       dict(event='case_result', id=case['id'], status=status)])
    if corrupted:
        events.append(dict(event='case_result', id=catalog['cases'][0]['id'], status='FAILED'))
    events.append(dict(event='run_end'))
    log = ''.join('PQC_CASE_EVENT ' + json.dumps(e) + '\n' for e in events)
    result = phase_result(catalog, 'R3', log, int('FAILED' in statuses or stage != 'test'),
                          stage=stage, provenance=provenance)
    (directory / 'R3.log').write_text(log)
    (directory / 'R3.json').write_text(json.dumps(result))
    return score(row, directory)


@pytest.mark.parametrize('status', ['FAILED', 'SKIPPED', 'ERROR', 'NOT_RUN'])
def test_nonpassing_candidate_targets_stay_in_denominator(candidate, status):
    row, catalog, _, _ = candidate
    before = copy.deepcopy(row['FAIL_TO_PASS'])
    report = record(candidate, [status] + ['PASSED'] * (len(catalog['cases']) - 1))
    counts = report['targets']['FAIL_TO_PASS']
    assert counts['total'] == len(before) == 64
    assert counts[status] == 1 and counts['PASSED'] == 63
    assert not report['resolved']
    assert row['FAIL_TO_PASS'] == before


def test_build_failure_scores_zero_instead_of_removing_targets(candidate):
    report = record(candidate, ['NOT_RUN'] * 64, stage='build')
    assert not report['resolved']
    assert report['targets']['FAIL_TO_PASS']['NOT_RUN'] == 64
    assert report['targets']['FAIL_TO_PASS']['pass_rate'] == 0


def test_corrupt_evidence_cannot_be_scored(candidate):
    with pytest.raises(ValueError, match='invalid case evidence'):
        record(candidate, ['PASSED'] * 64, corrupted=True)


def test_candidate_cannot_replace_reference_target_lists(rows):
    row = copy.deepcopy(rows['vlang__v-26711'])
    row['FAIL_TO_PASS'] = row['FAIL_TO_PASS'][1:]
    with pytest.raises(ValueError, match='targets differ'):
        load_reference(row)


@pytest.mark.parametrize('key', ['image_id', 'adapter_patch_sha256', 'test_patch_sha256', 'selection_command'])
def test_wrong_candidate_execution_rejected(candidate, key):
    candidate[2][key] = 'wrong'
    with pytest.raises(ValueError, match='execution differs'):
        record(candidate, ['PASSED'] * 64)


def test_negative_control_cannot_score_as_candidate(candidate):
    candidate[2]['execution'] = 'negative_control'
    with pytest.raises(ValueError, match='only gold or candidate'):
        record(candidate, ['PASSED'] * 64)


def test_grouped_promotion_cannot_overwrite_individual_targets(rows, tmp_path):
    with pytest.raises(ValueError, match='targets are frozen'):
        promote(rows['vlang__v-26711'], {'valid': True}, 'fix', 'test', 'v', 'v',
                manifest=tmp_path / 'instances.jsonl')


def test_both_manifests_use_identical_frozen_grading(rows):
    with (ROOT / 'instances.direct_pqc.implementations.nist_standard.jsonl').open() as stream:
        other = {r['instance_id']: r for r in map(json.loads, stream)}
    assert rows.keys() == other.keys()
    for iid, row in rows.items():
        assert row['FAIL_TO_PASS'] == other[iid]['FAIL_TO_PASS']
        assert row['PASS_TO_PASS'] == other[iid]['PASS_TO_PASS']
        assert row['pqc_bench'] == other[iid]['pqc_bench']
        reference, _ = load_reference(row)
        assert reference['phase_counts']['R2'] == {'NOT_RUN': sum(reference['phase_counts']['R3'].values())}


def test_offline_evaluation_cli_uses_frozen_targets(rows, reference_runs, tmp_path, monkeypatch):
    import sys
    from pqc_bench.evaluate import main
    iid = 'vlang__v-26711'
    output = tmp_path / 'scores'
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--instance-id', iid, '--run-dir',
                                     str(reference_runs / iid), '--output', str(output)])
    assert main() == 0
    report = json.loads((output / iid / 'evaluation.json').read_text())
    assert report['resolved']
    assert report['targets']['FAIL_TO_PASS']['total'] == len(rows[iid]['FAIL_TO_PASS'])
    assert json.loads((output / 'summary.json').read_text())['resolution_rate'] == 1


def test_default_run_routes_frozen_instances_to_individual_grading(rows, tmp_path, monkeypatch):
    import sys
    from unittest.mock import Mock
    from pqc_bench import run_instance
    import pqc_bench.individual_adapters.run as individual_run
    row = rows['vlang__v-26711']
    monkeypatch.setattr(sys, 'argv', ['run', '--instance-id', row['instance_id'],
                                     '--workdir', str(tmp_path / 'work'), '--skip-build'])
    monkeypatch.setattr(run_instance, 'load_pr_row', lambda *_: row)
    monkeypatch.setattr(run_instance, 'prepare_workdir', lambda *args: args[2].mkdir())
    monkeypatch.setattr(run_instance, 'verify_image_patches', lambda *_: None)
    grouped = Mock(side_effect=AssertionError('grouped parser must not grade individual IDs'))
    monkeypatch.setattr(run_instance, 'get_parser', grouped)
    calls = []
    def run(*args, **kwargs):
        calls.append((args, kwargs))
        args[2].mkdir()
        (args[2] / 'evaluation.json').write_text(json.dumps({'resolved': True}))
    monkeypatch.setattr(individual_run, 'run', run)
    assert run_instance.main() == 0
    assert len(calls) == 1
    assert calls[0][1]['phases'] == ('R1', 'R2', 'R3')
    grouped.assert_not_called()


def test_pass_to_pass_targets_are_also_required(candidate, tmp_path):
    # Build a separate, fully pinned fixture to exercise P2P: current real
    # references have no baseline passes, but the grading schema must support them.
    row, catalog, provenance, directory = candidate
    record(candidate, ['PASSED'] * 64)
    reference, _ = load_reference(row)
    reference = copy.deepcopy(reference)
    row = copy.deepcopy(row)
    stable = reference['grading_targets']['FAIL_TO_PASS'].pop()
    reference['grading_targets']['PASS_TO_PASS'] = [stable]
    reference['categories']['R2_NOT_RUN_TO_R3_PASS'].remove(stable)
    reference['categories']['R2_PASS_TO_R3_PASS'] = [stable]
    fixture = tmp_path / 'benchmark'
    adapter = fixture / row['pqc_bench']['grading']['adapter']
    adapter.mkdir(parents=True)
    for name in ('catalog.json', 'reporting.patch'):
        (adapter / name).write_bytes((directory / name).read_bytes())
    ref_file = fixture / row['pqc_bench']['grading']['reference']
    ref_file.parent.mkdir(parents=True)
    ref_file.write_text(json.dumps(reference))
    row.update(reference['grading_targets'])
    row['pqc_bench']['grading']['reference_sha256'] = fingerprint(reference)
    for kind in row['pqc_bench']['categories']:
        row['pqc_bench']['categories'][kind] = reference['categories'][kind]
        row['pqc_bench']['counts'][kind] = len(reference['categories'][kind])
    statuses = ['FAILED' if c['id'] == stable else 'PASSED' for c in catalog['cases']]
    record(candidate, statuses)
    report = score(row, directory, root=fixture)
    assert report['targets']['FAIL_TO_PASS']['pass_rate'] == 1
    assert report['targets']['PASS_TO_PASS']['FAILED'] == 1
    assert not report['resolved']


@pytest.mark.parametrize('rebuilt', [False, True])
def test_reference_cli_uses_selected_manifest(rows, tmp_path, monkeypatch, rebuilt):
    """A one-task manifest must select its own image, not the 15-task inventory."""
    import sys
    import pqc_bench.individual_adapters.run as runner
    import pqc_bench.individual_adapters.grading as grading
    from replication.build_images import local_row

    row = copy.deepcopy(rows['cloudflare__circl-470'])
    reference, _ = load_reference(row)
    if rebuilt:
        row, reference = local_row(row, reference, 'sha256:' + 'a' * 64,
                                   '.local-images/references/task.json')
    bundle = tmp_path / row['pqc_bench']['grading']['adapter']
    bundle.mkdir(parents=True)
    for name in ('catalog.json', 'reporting.patch'):
        (bundle / name).write_bytes((ROOT / row['pqc_bench']['grading']['adapter'] / name).read_bytes())
    path = tmp_path / row['pqc_bench']['grading']['reference']
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reference))
    manifest = tmp_path / 'instances.jsonl'
    manifest.write_text(json.dumps(row) + '\n')
    monkeypatch.setattr(runner, 'BENCH', tmp_path)
    monkeypatch.setattr(grading, 'load_reference', lambda r: load_reference(r, root=tmp_path))
    calls = []
    monkeypatch.setattr(runner, 'run', lambda *args: calls.append(args))
    monkeypatch.setattr(sys, 'argv', ['cases run', '--manifest', str(manifest),
                                    '--output', str(tmp_path / 'results')])
    runner.main()
    assert len(calls) == 1
    assert calls[0][0]['instance_id'] == row['instance_id']
    assert calls[0][1] == bundle
    assert calls[0][3] == reference['image_id']
    assert calls[0][4] == ('R1', 'R2', 'R3')

    # A modified reference must fail validation before any container is started.
    calls.clear()
    reference['image_id'] = 'sha256:' + 'b' * 64
    path.write_text(json.dumps(reference))
    with pytest.raises(ValueError, match='reference fingerprint mismatch'):
        runner.main()
    assert not calls
