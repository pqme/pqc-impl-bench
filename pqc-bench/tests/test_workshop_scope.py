"""The workshop's runnable configuration must contain exactly its frozen selection."""
import hashlib
import json
from pathlib import Path
import tomllib

from pqc_bench.catalog import INSTANCES
from pqc_bench.paths import BENCH
from pqc_bench.run_instance import DEFAULT_JSONL

IDS = {
    'RustCrypto__signatures-877', 'Xor-el__CryptoLib4Pascal-115',
    'cloudflare__circl-470', 'cloudflare__circl-480', 'cloudflare__circl-512',
    'open-quantum-safe__liboqs-1919', 'open-quantum-safe__liboqs-2175',
    'openjdk__jdk-21478', 'openjdk__jdk-21364',
    'openssl__openssl-26715-a', 'openssl__openssl-26715-b',
    'orion-rs__orion-431', 'orion-rs__orion-654', 'randombit__botan-3893',
    'vlang__v-26711',
}


def test_selection_is_the_default_and_compatibility_manifest_matches():
    assert DEFAULT_JSONL == BENCH / 'instances.jsonl'
    with DEFAULT_JSONL.open() as stream:
        ids = [json.loads(line)['instance_id'] for line in stream]
    assert len(ids) == len(IDS)
    assert set(ids) == IDS
    paths = [DEFAULT_JSONL, BENCH / 'instances.direct_pqc.implementations.nist_standard.jsonl']
    digests = []
    for path in paths:
        with path.open('rb') as stream:
            digests.append(hashlib.file_digest(stream, 'sha256').digest())
    assert digests[0] == digests[1]


def test_all_active_assets_are_scoped_to_the_workshop():
    assert set(INSTANCES) == IDS
    assert {p.stem for p in (BENCH / 'issues').glob('*.md') if '__' in p.stem} == IDS
    specs = tomllib.loads((BENCH.parent / 'harness/instances/spec_documents.toml').read_text())
    assert set(specs['documents']) == IDS
    coverage = json.loads((BENCH / 'acvp/findings/coverage.json').read_text())
    assert {r['instance_id'] for r in coverage['rows']} == IDS
    repos = {record['repo'] for record in INSTANCES.values()}
    for directory in ('recipes', 'acvp/drivers'):
        paths = list((BENCH / directory).rglob('*.toml'))
        # Cargo.toml files under driver directories are source dependencies.
        configs = [p for p in paths if len(p.relative_to(BENCH / directory).parts) == 2]
        assert {p.parent.name + '/' + p.stem for p in configs} == repos
        for path in configs:
            config = tomllib.loads(path.read_text())
            assert set(config.get('instances', {})) <= IDS
            for driver in config.get('vector_sets', {}).values():
                assert driver['interface_issue'] in IDS
    assert {p.name for p in (BENCH / 'acvp/patches').iterdir() if p.is_dir()} <= IDS
