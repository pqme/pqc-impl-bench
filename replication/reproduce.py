"""Verify replication inputs and reproduce paper tables without Docker or APIs."""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from replication.evidence import check_files, load


def check(dataset: bool = False) -> dict:
    lock = json.loads((ROOT / 'replication/artifacts.lock.json').read_text())
    # Table replay uses tracked aggregates, not the separately distributed index.
    checked_lock = {**lock, 'files': {name: sha for name, sha in lock['files'].items()
        if dataset or name not in {
            'vector-rag/pqc_specs-bf16.snapshot',
            'pqc-bench/experiments/openssl_split/instances.jsonl'}}}
    errors = check_files(ROOT, checked_lock)
    evidence = load(ROOT / 'replication/results/paper_results.json')
    if dataset:
        sys.path.insert(0, str(ROOT / 'pqc-bench'))
        from pqc_bench.recipes import get_recipe, recipe_digest

        path = ROOT / 'pqc-bench/instances.jsonl'
        text = path.read_text()
        if text.startswith('version https://git-lfs.github.com/spec/v1'):
            raise ValueError('Dataset is an LFS pointer; use replication/download_artifacts.py or git lfs pull.')
        if hashlib.sha256(path.read_bytes()).hexdigest() != lock['dataset_sha256']:
            errors.append('dataset bytes differ from the package lock')
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        tasks = {t['instance_id']: t for t in evidence['tasks']}
        if len(rows) != len(tasks) or {r['instance_id'] for r in rows} != set(tasks):
            errors.append('dataset instance IDs differ from paper evidence')
        aliases = ROOT / 'pqc-bench/instances.direct_pqc.implementations.nist_standard.jsonl'
        if aliases.read_bytes() != path.read_bytes():
            errors.append('the two dataset manifests differ')
        for row in rows:
            iid = row['instance_id']
            recipe = get_recipe(row['repo'], iid)
            execution = row['pqc_bench']['execution']
            if execution['recipe_digest'] != recipe_digest(recipe):
                errors.append(f'{iid}: recipe fingerprint differs from the current task recipe')
            if execution['test_command'] != recipe.test_command:
                errors.append(f'{iid}: test command differs from the current task recipe')
            if row.get('prPrimaryLanguage') and row['prPrimaryLanguage'] != row.get('primaryLanguage'):
                errors.append(f'{iid}: published language labels disagree')
            if iid not in tasks:
                continue
            if len(row['FAIL_TO_PASS']) + len(row['PASS_TO_PASS']) != tasks[iid]['pr_total']:
                errors.append(f'{iid}: PR target count differs')
            grading = row['pqc_bench']['grading']
            ref = json.loads((ROOT / 'pqc-bench' / grading['reference']).read_text())
            digest = hashlib.sha256(json.dumps(ref, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
            if digest != grading['reference_sha256']:
                errors.append(f'{iid}: frozen reference hash mismatch')
            for field, ref_key in [('patch', 'gold_patch_sha256'), ('test_patch', 'test_patch_sha256')]:
                if hashlib.sha256(row[field].encode()).hexdigest() != ref[ref_key]:
                    errors.append(f'{iid}: {field} does not match reference')
            if row['pqc_bench']['execution']['base_image'] != lock['images'][iid]:
                errors.append(f'{iid}: image reference differs')
    if errors:
        raise ValueError('\n'.join(errors))
    return evidence


def tables(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name in ('generate_results_tables.py', 'generate_stats_tables.py'):
        subprocess.run([sys.executable, str(ROOT / 'replication/scripts' / name),
                        '--output-dir', str(output.resolve())], check=True, stdout=subprocess.PIPE, text=True)
    expected = ROOT / 'replication/expected_tables'
    names = ('main_results', 'task_results', 'ablation_results', 'dataset_summary', 'instance_cases', 'acvp_coverage')
    for name in names:
        path = name + '.tex'
        if (output / path).read_bytes() != (expected / path).read_bytes():
            raise ValueError(f'generated table differs from frozen reference: {path}')
    print('PASS: all six tables exactly match the frozen reference tables.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', action='store_true', help='Also verify dataset payloads, retrieval snapshot, and frozen grading references.')
    parser.add_argument('--output-dir', type=Path, help='Keep generated table copies here; default uses a temporary directory.')
    args = parser.parse_args()
    try:
        evidence = check(args.dataset)
        print(f'PASS: integrity checks; {len(evidence["tasks"])} tasks, {len(evidence["attempts"])} recorded attempts.')
        if args.output_dir:
            tables(args.output_dir)
        else:
            with tempfile.TemporaryDirectory(prefix='pqc-replication-') as tmp:
                tables(Path(tmp))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
