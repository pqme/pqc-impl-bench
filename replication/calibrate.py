"""Sequential release calibration: scrub/probe, gold and empty PR, gold ACVP.

Uses the current Docker daemon. Preserves pre-existing images. No model API calls.
This validates a fresh package checkout on an existing host, not a new machine.
"""
import argparse
import datetime
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'harness/src'), str(ROOT/'pqc-bench')]
from pqcbench.dataset.loader import load_instances
from pqcbench.grading.pr_cases import Evaluator, ensure_image, read_evaluation, reference_image_id
from pqcbench.grading.acvp import AcvpGrader
from pqcbench.grading.verdict import classify
from pqcbench.images.task_image import build_task_image, probe_task_image, docker
from pqcbench.paths import default_layout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--instance', action='append')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    layout = default_layout()
    instances = load_instances(layout.instances_dir, only=args.instance or ())
    existing = set(docker('image', 'ls', '-q', '--no-trunc').split())
    report = {'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'environment': {'platform': platform.platform(), 'python': platform.python_version(),
                              'cpus': os.cpu_count(), 'docker': docker('version', '--format', '{{json .Server}}')},
              'fresh_machine': False,
              'manifest_sha256': hashlib.sha256(layout.source_jsonl.read_bytes()).hexdigest(), 'checks': []}
    for instance in instances:
        iid = instance.instance_id
        target = out / iid
        target.mkdir()
        check = {'instance_id': iid}
        task = None
        source = None
        started = time.monotonic()
        try:
            expected = reference_image_id(layout.grading_root, instance.grading.reference)
            source = ensure_image(instance.execution.base_image, expected)
            check['source_image_id'] = source
            check['reference_sha256'] = instance.grading.reference_sha256
            task = build_task_image(instance, source, expected)
            probe = probe_task_image(instance, task.ref)
            check['probe'] = probe.checks
            evaluator = Evaluator(root=layout.grading_root, manifest=layout.source_jsonl)
            for name, patch in [('gold', instance.patch_path.read_text()),
                ('empty', 'diff --git a/zz_release_probe.txt b/zz_release_probe.txt\nnew file mode 100644\n--- /dev/null\n+++ b/zz_release_probe.txt\n@@ -0,0 +1 @@\n+1\n')]:
                evaluator.evaluate({iid: patch}, target/name, log=target/f'{name}.log', scrubbed_image=task.image_id)
                outcome = classify(read_evaluation(target/name, iid), patch_text=patch)
                check[name] = {'verdict': outcome.verdict.value, 'passed': outcome.f2p.passed, 'total': outcome.f2p.total}
            score = AcvpGrader(root=layout.grading_root, manifest=layout.source_jsonl).grade(
                iid, task.image_id, target/'acvp', log=target/'acvp.log', gold_plus_acvp=True)
            check['acvp'] = {'status': score.status, 'passed': score.passed, 'total': score.total, 'not_run': score.not_run}
            check['status'] = 'passed' if (probe.ok and check['gold']['verdict']=='RESOLVED' and check['empty']['verdict']!='RESOLVED' and score.status=='PASSED' and score.passed==score.total and score.not_run==0) else 'failed'
        except Exception as exc:
            check.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        finally:
            # Never remove pre-existing source images or another run's containers.
            for image in [task.image_id if task else None, source]:
                if image and image not in existing:
                    try:
                        docker('image', 'rm', image, check=False, timeout=120)
                    except Exception as exc:
                        check.setdefault('cleanup_warnings', []).append(str(exc))
            check['seconds'] = round(time.monotonic()-started, 2)
            report['checks'].append(check)
            (out/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
            print(iid,check['status'],flush=True)
    return int(any(c['status']!='passed' for c in report['checks']))

if __name__ == '__main__':
    raise SystemExit(main())
