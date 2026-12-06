"""Maintainer command: freeze the paper's selected local runs, never discover newer runs.

The output contains counts/configuration/provenance, not trajectories or credentials.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from replication.evidence import validate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / 'harness/scripts'))
    import export_results_xlsx as ex
    snapshot = json.loads((ROOT / 'replication/results/results_tables_evidence.json').read_text())
    models = ['gpt-6.1-sol', 'kimi-k3.1-pro', 'glm-5.3-flashx']
    runs = {tuple(k.split('/')): ROOT / v for k, v in snapshot['runs'].items()}
    collected = ex.collect(runs)
    cells = {(r['model'], r['kind'], r['iid'], r['metric']): r for r in collected}
    manifest = {r['instance_id']: r for r in map(json.loads, (ROOT / 'pqc-bench/instances.jsonl').read_text().splitlines())}
    data = dict(schema_version=1, models=models, model_names={m: ex.MODEL_NAMES[m] for m in models},
                ablation_model='gpt-6.1-sol', tasks=[], runs=[], attempts=[])
    def provenance(path):
        return {'path': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    for label, alg, iid in ex.TASKS:
        row = manifest[iid]
        data['tasks'].append(dict(instance_id=iid, label=label, algorithm=alg,
            pr_total=len(row['FAIL_TO_PASS']) + len(row['PASS_TO_PASS']),
            acvp_total={'ML-KEM':435, 'ML-DSA':1335, 'SLH-DSA':1248}[alg]))
    for (model, kind), directory in runs.items():
        inference = Path(str(directory).replace('/out/evaluation/', '/out/inference/'))
        meta = json.loads((inference / 'run.json').read_text())
        data['runs'].append(dict(model=model, kind=kind, run_id=directory.name,
            evaluation_path=str(directory.relative_to(ROOT)), fingerprint=meta['fingerprint'],
            configuration=meta['spec'], agent=meta['agent'], spec_service=meta.get('spec_service'),
            template_sha256=meta['template_sha256'], source=provenance(inference / 'run.json')))
        for _, _, iid in ex.TASKS:
            result = directory / iid / 's0/result.json'
            manual = not result.exists()
            if manual:
                result = result.with_name('manual-result.json')
            grade = json.loads(result.read_text())
            pred_path = inference / iid / 's0/prediction.json'
            pred = json.loads(pred_path.read_text())
            if pred['cost'].get('unknown'):
                raise ValueError(f'unknown model cost: {pred_path}')
            metrics = {}
            for metric in (['pr'] if kind == 'Correctness' else ['pr', 'acvp']):
                row = cells[model, kind, iid, metric]
                metrics[metric] = {k: row[k] for k in ('passed', 'total', 'outcome')}
                note = ex.MANUAL_OUTCOMES.get((directory.name, metric, iid))
                if note:
                    metrics[metric]['classification_note'] = note[1]
            data['attempts'].append(dict(model=model, kind=kind, instance_id=iid, run_id=directory.name,
                metrics=metrics, iterations=pred['iterations'], exit_status=pred['exit_status'],
                cost_usd=pred['cost']['gateway_usd'], model_patch_sha256=pred['model_patch_sha256'],
                manual=manual, adjudication=grade.get('reason') if manual else None,
                sources=[provenance(result), provenance(pred_path)]))
    validate(data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + '\n')
    print(f'Frozen {len(data["attempts"])} attempts in {args.output}')


if __name__ == '__main__':
    main()
