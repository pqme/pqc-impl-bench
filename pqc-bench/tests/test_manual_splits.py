"""Manual splits preserve selection while accepting real base-relative solutions."""
import copy
import json
from pathlib import Path

import pytest

from pqc_bench.diffs import file_path, split_file_diffs
from pqc_bench.individual_adapters.run import validate_candidate
from pqc_bench.manual_splits import candidate_test_patch, reviewed_split
from pqc_bench.patching import build_patches

ROOT = Path(__file__).resolve().parents[1]
IDS = ('RustCrypto__signatures-877', 'orion-rs__orion-431', 'orion-rs__orion-654')


@pytest.fixture(scope='module')
def rows():
    result = {}
    with (ROOT / 'instances.jsonl').open() as stream:
        for line in stream:
            row = json.loads(line)
            if row['instance_id'] in IDS:
                result[row['instance_id']] = row
    return result


@pytest.mark.parametrize('iid', IDS)
def test_manual_override_survives_regeneration_and_rejects_drift(rows, iid):
    row = copy.deepcopy(rows[iid])
    assert reviewed_split(row)
    row.pop('pqc_bench')
    # No recipe/raw-file classification is needed for reviewed overrides.
    assert build_patches(row, None) == (row['patch'], row['test_patch'])
    row['patch'] += '\n'
    with pytest.raises(ValueError, match='reviewed manual split'):
        build_patches(row, None)


@pytest.mark.parametrize('iid', IDS)
def test_candidates_can_supply_shared_implementation_but_not_selected_tests(rows, iid, tmp_path):
    row = rows[iid]
    cat = json.loads((ROOT / 'experiments/individual_cases/adapters' / iid / 'catalog.json').read_text())
    staged, shared = candidate_test_patch(row, cat, '')
    paths = {file_path(d) for d in split_file_diffs(staged)}
    assert not shared & paths
    assert set(cat['source_files']) <= paths
    # Gold is relative to the test-first tree, so its positive control keeps all tests.
    assert candidate_test_patch(row, cat, row['patch'])[0] == row['test_patch']
    candidate = tmp_path / 'candidate.patch'
    candidate.write_text(row['patch'])
    validate_candidate(row, cat, candidate)
    # A real model can add an implementation file at the untouched base.
    path = next(p for p in shared if p != 'ml-dsa/src/lib.rs')
    candidate.write_text(f'diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+pub fn implementation() {{}}\n')
    validate_candidate(row, cat, candidate)
    selected = next(p for p in cat['source_files'] if p.endswith('.rs'))
    candidate.write_text(f'diff --git a/{selected} b/{selected}\n--- a/{selected}\n+++ b/{selected}\n@@ -1 +1 @@\n-old\n+tampered\n')
    with pytest.raises(ValueError, match='frozen PR tests'):
        validate_candidate(row, cat, candidate)
    cat['source_files'][path] = '0' * 64
    with pytest.raises(ValueError, match='selected test/fixture'):
        candidate_test_patch(row, cat, '')


@pytest.mark.parametrize('iid', IDS)
def test_candidate_evidence_pins_the_applied_test_selection(rows, iid, tmp_path):
    import tarfile
    from pqc_bench.individual_adapters.grading import score

    spec = reviewed_split(rows[iid])
    archive = ROOT / 'experiments/individual_cases/evidence' / spec['reference_evidence'] / 'candidate-controls.tar.gz'
    with tarfile.open(archive) as source:
        for name in ('catalog.json', 'reporting.patch', 'R3.json', 'R3.log'):
            (tmp_path / name).write_bytes(source.extractfile(f'base-candidate/{iid}/{name}').read())
    assert score(rows[iid], tmp_path)['resolved']
    result = json.loads((tmp_path / 'R3.json').read_text())
    for key, value in (('applied_test_patch_sha256', '0' * 64),
                       ('omitted_unselected_test_paths', ['tests/tampered.rs'])):
        changed = copy.deepcopy(result)
        changed['provenance'][key] = value
        (tmp_path / 'R3.json').write_text(json.dumps(changed))
        with pytest.raises(ValueError, match='test selection differs'):
            score(rows[iid], tmp_path)


def test_rustcrypto_test_dependencies_are_test_side(rows):
    import tomllib
    row = rows['RustCrypto__signatures-877']
    spec = reviewed_split(row)
    manifest = 'ml-dsa/Cargo.toml'
    diff = next(d for d in split_file_diffs(row['test_patch']) if file_path(d) == manifest)
    added = '\n'.join(line[1:] for line in diff.splitlines() if line.startswith('+') and not line.startswith('+++'))
    metadata = tomllib.loads(added)
    assert metadata == spec['cargo_test_metadata'][manifest]
    assert set(metadata) == {'dev-dependencies', 'bench'}
    assert set(metadata['dev-dependencies']) == {'criterion', 'hex', 'hex-literal', 'rand', 'serde', 'serde_json'}
    gold = next(d for d in split_file_diffs(row['patch']) if file_path(d) == manifest)
    assert not any(line.startswith('+[dev-dependencies]') or line.startswith('+serde') for line in gold.splitlines())
    assert '+sha3 = ' in gold and '+hybrid-array = ' in gold


@pytest.mark.parametrize('existing', ['', '[dev-dependencies]\nserde = "0.9"\nextra = "1"\n',
    '[dev-dependencies.serde]\nversion = "0.9"\nfeatures = ["rc"]\n'])
def test_cargo_test_metadata_merge_preserves_production_configuration(rows, existing):
    import tomllib
    from pqc_bench.manual_splits import merge_cargo_test_metadata
    metadata = reviewed_split(rows['RustCrypto__signatures-877'])['cargo_test_metadata']['ml-dsa/Cargo.toml']
    content = ('[package]\nname = "candidate"\nversion = "0.1.0"\n'
               'description = """A multiline description with [dev-dependencies] in it."""\n'
               '[dependencies]\nsha3 = { version = "0.11.0-pre.4", default-features = false }\n'
               '[features]\ndefault = ["custom"]\ncustom = []\n'
               '[[bench]]\nname = "candidate-bench"\nharness = false\n' + existing)
    before = tomllib.loads(content)
    after = tomllib.loads(merge_cargo_test_metadata(content, metadata))
    assert {k: v for k, v in before.items() if k not in metadata} == {k: v for k, v in after.items() if k not in metadata}
    assert after['dev-dependencies']['hex']['features'] == ['serde']
    assert after['dev-dependencies']['serde']['features'] == ['derive']
    assert after['dev-dependencies']['serde_json'] == '1.0.132'
    assert after['bench'] == before['bench'] + metadata['bench']
    if 'extra' in before.get('dev-dependencies', {}):
        assert after['dev-dependencies']['extra'] == '1'
    with pytest.raises(ValueError, match='only Cargo test metadata'):
        merge_cargo_test_metadata(content, {'dependencies': {'sha3': '0.10'}})


def test_cargo_test_metadata_is_part_of_candidate_provenance(rows, tmp_path):
    import tarfile
    from pqc_bench.individual_adapters.grading import score
    row = rows['RustCrypto__signatures-877']
    spec = reviewed_split(row)
    archive = ROOT / 'experiments/individual_cases/evidence' / spec['reference_evidence'] / 'candidate-controls.tar.gz'
    with tarfile.open(archive) as source:
        for name in ('catalog.json', 'reporting.patch', 'R3.json', 'R3.log'):
            (tmp_path / name).write_bytes(source.extractfile(f"base-candidate/{row['instance_id']}/{name}").read())
    result = json.loads((tmp_path / 'R3.json').read_text())
    result['provenance'].pop('cargo_test_metadata_sha256')
    (tmp_path / 'R3.json').write_text(json.dumps(result))
    with pytest.raises(ValueError, match='test metadata differs'):
        score(row, tmp_path)
