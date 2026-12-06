"""Validate portable, aggregate run evidence without Docker or model credentials."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

KINDS = {'Correctness', 'Conformance', 'Statement only'}
OUTCOMES = {'Pass', 'Build failure', 'Test failure', 'Empty patch'}


def load(path: Path) -> dict:
    data = json.loads(path.read_text())
    validate(data)
    return data


def validate(data: dict) -> None:
    if data.get('schema_version') != 1:
        raise ValueError('unsupported results evidence schema')
    tasks = {t['instance_id']: t for t in data['tasks']}
    if len(tasks) != len(data['tasks']) or not tasks:
        raise ValueError('duplicate or missing tasks')
    models = data['models']
    if len(set(models)) != len(models) or not models:
        raise ValueError('duplicate or missing models')
    expected_runs = {(m, k) for m in models for k in ('Correctness', 'Conformance')}
    expected_runs |= {(data['ablation_model'], 'Statement only')}
    if data['ablation_model'] not in models:
        raise ValueError('unknown ablation model')
    actual_runs = {(r['model'], r['kind']) for r in data['runs']}
    if actual_runs != expected_runs or len(actual_runs) != len(data['runs']):
        raise ValueError('missing, duplicate or unexpected experiment runs')
    runs = {(r['model'], r['kind']): r for r in data['runs']}
    expected = {(m, k, iid) for m, k in expected_runs for iid in tasks}
    seen = set()
    for attempt in data['attempts']:
        key = (attempt['model'], attempt['kind'], attempt['instance_id'])
        if key not in expected or key in seen:
            raise ValueError(f'duplicate or unexpected attempt: {key}')
        seen.add(key)
        if attempt['run_id'] != runs[key[:2]]['run_id']:
            raise ValueError(f'run identity mismatch: {key}')
        metrics = {'pr'} if attempt['kind'] == 'Correctness' else {'pr', 'acvp'}
        if set(attempt['metrics']) != metrics:
            raise ValueError(f'missing or unexpected metrics: {key}')
        for metric, counts in attempt['metrics'].items():
            total = tasks[key[2]][metric + '_total']
            passed = counts['passed']
            if type(passed) is not int or type(counts['total']) is not int:
                raise ValueError(f'non-integer counts: {key}')
            if counts['total'] != total or not 0 <= passed <= total or total <= 0:
                raise ValueError(f'invalid denominator/count: {key} {metric}')
            if counts['outcome'] not in OUTCOMES:
                raise ValueError(f'unknown outcome: {key}')
            if (passed == total) != (counts['outcome'] == 'Pass'):
                raise ValueError(f'outcome/count mismatch: {key}')
        cost = attempt['cost_usd']
        if not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
            raise ValueError(f'invalid cost: {key}')
        if type(attempt['iterations']) is not int or attempt['iterations'] < 0:
            raise ValueError(f'invalid step count: {key}')
        if attempt['manual'] and not attempt.get('adjudication'):
            raise ValueError(f'manual result without explanation: {key}')
    if seen != expected:
        raise ValueError(f'missing {len(expected - seen)} attempts')


def check_files(root: Path, lock: dict) -> list[str]:
    """Check pinned local files; missing LFS payloads are reported as mismatches."""
    errors = []
    for relative, expected in lock['files'].items():
        path = root / relative
        if not path.is_file():
            errors.append(f'missing {relative}')
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            errors.append(f'SHA-256 mismatch: {relative}')
    return errors
