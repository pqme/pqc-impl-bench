"""Self-contained task publication preserves contracts and excludes private notes."""

import copy
import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from pqc_bench.manifest import promote
from pqc_bench.model_visible_issue import (
    load_issue_fields, render_issue_fields, sync_issue_fields,
)
from pqc_bench.report import categorize

BENCH = Path(__file__).resolve().parents[1]
ISSUE = """---
instance_id: example__repo-1
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
private_metadata: NEVER_PUBLISH_METADATA
---
# Example feature

## Problem Statement

Implement the feature.

## Requirements

- Accept the following sizes:

  | Input | Size |
  | --- | ---: |
  | Seed | 32 |
- Preserve existing behavior.

## Interface

### Generate

Kind: function
Location: example.api

Expose this signature:

```python
def Generate(seed: bytes) -> bytes: ...
```

### Key

Kind: class
Location: example.api

Provide byte serialization.

---

## Verification Scope

NEVER_PUBLISH_PRIVATE_NOTES
"""


@pytest.fixture
def issues(tmp_path):
    directory = tmp_path / 'issues'
    directory.mkdir()
    (directory / 'example__repo-1.md').write_text(ISSUE)
    return directory


def test_extract_preserves_tables_signatures_and_excludes_private_notes(issues):
    fields = load_issue_fields('example__repo-1', issues)
    assert fields['problem_statement'] == '# Example feature\n\n## Problem Statement\n\nImplement the feature.'
    assert len(fields['requirements']) == 2
    assert '| Seed | 32 |' in fields['requirements'][0]
    assert fields['requirements'][1] == 'Preserve existing behavior.'
    assert [entry['name'] for entry in fields['interface']] == ['Generate', 'Key']
    assert fields['interface'][0]['kind'] == 'function'
    assert fields['interface'][0]['location'] == 'example.api'
    assert 'def Generate(seed: bytes) -> bytes: ...' in fields['interface'][0]['description']
    rendered = render_issue_fields(fields)
    assert 'NEVER_PUBLISH' not in rendered
    assert rendered.count('## Requirements\n') == 1
    assert rendered.count('## Interface\n') == 1


def test_sync_retains_all_non_task_fields_and_is_idempotent(tmp_path, issues):
    row = {'instance_id': 'example__repo-1', 'problem_statement': 'old PR body',
           'requirements': ['old'], 'interface': [],
           'acvp_issue': {'problem_statement': 'separate ACVP task'}, 'acvp_patch': 'extra diff',
           'patch': 'gold\n', 'test_patch': 'test\n', 'FAIL_TO_PASS': ['new'],
           'pqc_bench': {'counts': {'R2_NOT_RUN_TO_R3_PASS': 1},
                         'execution': {'base_image': 'ghcr.io/example/image@sha256:abc'}}}
    manifest = tmp_path / 'instances.jsonl'
    manifest.write_text(json.dumps(row) + '\n')
    assert sync_issue_fields(manifest, issues) == 1
    after = json.loads(manifest.read_text())
    for key in row.keys() - {'problem_statement', 'requirements', 'interface'}:
        assert after[key] == row[key]
    assert after['issue'] == load_issue_fields('example__repo-1', issues)
    assert not {'problem_statement', 'requirements', 'interface'} & after.keys()
    saved = manifest.read_bytes()
    sync_issue_fields(manifest, issues)
    assert manifest.read_bytes() == saved


def test_failed_sync_does_not_partially_replace_manifest(tmp_path, issues):
    manifest = tmp_path / 'instances.jsonl'
    original = '\n'.join(json.dumps({'instance_id': name}) for name in
                         ('example__repo-1', 'missing__repo-2')) + '\n'
    manifest.write_text(original)
    with pytest.raises(ValueError, match='no enforced issue'):
        sync_issue_fields(manifest, issues)
    assert manifest.read_text() == original


def test_promotion_publishes_reviewed_issue_fields(tmp_path, issues):
    fields = load_issue_fields('example__repo-1', issues)
    cats = categorize({'new': 'FAILED'}, {'new': 'PASSED'})
    summary = {'valid': True, 'categories': cats, 'counts': {k: len(v) for k, v in cats.items()}}
    manifest = tmp_path / 'instances.jsonl'
    with patch('pqc_bench.manifest.load_issue_fields', return_value=fields):
        promote({'instance_id': 'example__repo-1', 'problem_statement': 'old'},
                summary, 'gold', 'test', 'pytest', 'generic', manifest=manifest)
    row = json.loads(manifest.read_text())
    assert row['issue'] == fields
    assert not fields.keys() & row.keys()
    assert row['FAIL_TO_PASS'] == ['new']


@pytest.mark.parametrize('key,value', [
    ('requirements', 'not a list'), ('requirements', []), ('interface', []),
    ('interface', [{'name': 'Missing contract'}]),
])
def test_incomplete_embedded_contract_is_rejected(issues, key, value):
    fields = copy.deepcopy(load_issue_fields('example__repo-1', issues))
    fields[key] = value
    with pytest.raises(ValueError):
        render_issue_fields(fields)


def test_all_published_tasks_match_reviewed_issues():
    seen = []
    with (BENCH / 'instances.jsonl').open() as source:
        for line in source:
            row = json.loads(line)
            fields = load_issue_fields(row['instance_id'])
            assert fields is not None
            assert row['issue'] == fields
            assert not fields.keys() & row.keys()
            prompt = render_issue_fields(row['issue'])
            assert '## Additional Expectations' not in prompt
            for heading in ('Verification Scope', 'Reconstruction Evidence', 'Requirement Coverage', 'Historical PR scope', 'Leakage Audit', 'Adjudication'):
                assert f'## {heading}' not in prompt
            raw = (BENCH / 'issues' / f"{row['instance_id']}.md").read_text()
            assert re.findall(r'(?m)^## (.+)$', raw) == [
                'Problem Statement', 'Requirements', 'Interface'
            ]
            assert raw.count('\n---\n') == 1  # Only the metadata closing delimiter.
            changed_paths = set(re.findall(r'(?m)^diff --git a/.* b/(.*)$', row['patch']))
            for entry in fields['interface']:
                for location in entry['location'].split('; '):
                    assert not location.startswith('/') and 'github.com' not in location
                    assert '..' not in location.split('/')
                    assert location in changed_paths or (
                        location.endswith('/')
                        and any(path.startswith(location) for path in changed_paths)
                    ), (row['instance_id'], entry['name'], location)
            seen.append(row['instance_id'])
    assert len(set(seen)) == len(seen) == 15


def test_publication_rejects_issue_for_another_instance(issues):
    path = issues / 'example__repo-1.md'
    path.write_text(ISSUE.replace('instance_id: example__repo-1', 'instance_id: wrong__repo-2'))
    with pytest.raises(ValueError, match='frontmatter instance_id'):
        load_issue_fields('example__repo-1', issues)
