"""Diagnostic full-corpus runner; never changes registered benchmark scopes.

Reuses the existing message/mu control oracles. Expected results remain host-only;
only prompts and implementation/adapter sources are mounted into the container.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
from types import SimpleNamespace
from typing import Callable
import internal_api as messages
import external_mu as representatives

BENCH = messages.BENCH
from pqc_bench.acvp import drivers, grading, vectors

@dataclass(frozen=True)
class Experiment:
    instance: str
    repo: str
    family: str
    injections: dict[str, Callable[[str], str]]
    patches: tuple[Path, ...] = ()
    # Known conformance failures must stay visible, not become exclusions.
    expected_failures: dict[str, int] = field(default_factory=dict)
    # Commands for sets registered as deliberately unsupported (e.g. keyGen).
    driver_overrides: dict[str, dict] = field(default_factory=dict)
    script: Path = field(default_factory=lambda: Path(sys.argv[0]).resolve())


def variants(algorithm: str, prompt: dict) -> list[str]:
    names = ['main', *messages.controls_for(algorithm)]
    if any(g.get('externalMu') for g in prompt['testGroups']):
        names += list(representatives.CONTROLS)
    return names


def strict_grade(response: dict, vector_set) -> list:
    """Require exactly one answer for every published case before grading."""
    expected = {(g['tgId'], t['tcId']) for g in vector_set.prompt['testGroups']
                for t in g['tests']}
    seen = set()
    for g in response['testGroups']:
        for t in g['tests']:
            key = (g['tgId'], t['tcId'])
            if any(type(x) is not int for x in key) or key in seen:
                raise ValueError(f'invalid or duplicate case identifier: {key}')
            seen.add(key)
    if seen != expected:
        raise ValueError(f'missing cases: {sorted(expected-seen)}; extra: {sorted(seen-expected)}')
    return grading.grade(response, vector_set.expected_results)


def run(experiment: Experiment, argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--manifest', type=Path, default=messages.MANIFEST)
    parser.add_argument('--timeout', type=int, default=7200)
    args = parser.parse_args(argv)
    root = args.output_dir.resolve(); root.mkdir(parents=True, exist_ok=False)
    inputs = root/'input'; inputs.mkdir()
    with args.manifest.open() as stream:
        row = next(r for line in stream if (r := json.loads(line))['instance_id'] == experiment.instance)
    image = 'pqc-bench/' + experiment.instance.lower() + ':v0'
    base = subprocess.check_output(['docker','run','--rm','--network','none',image,
                                    'git','rev-parse','HEAD'],text=True).strip()
    if base != row['base_commit']:
        raise ValueError(f'image base {base} does not match {row["base_commit"]}')
    gold = row['patch']; (inputs/'gold.patch').write_text(gold)
    patch_info = []
    for i, patch in enumerate(experiment.patches):
        data = patch.read_bytes(); (inputs/f'modification-{i}.patch').write_bytes(data)
        patch_info.append(dict(path=patch.relative_to(BENCH).as_posix(),sha256=hashlib.sha256(data).hexdigest()))
    injected = messages._stage_drivers(experiment, inputs/'drivers')
    algorithms = tuple(f'{experiment.family}-{mode}-FIPS{204 if experiment.family=="ML-DSA" else 205}'
                       for mode in ('keyGen','sigGen','sigVer'))
    registered = {a:drivers.get_driver(experiment.repo,a) for a in algorithms}
    execution = {a:replace(d, **experiment.driver_overrides.get(a, {})) for a,d in registered.items()}
    loaded = {a:vectors.load(a) for a in algorithms}
    for algorithm, vs in loaded.items():
        for variant in variants(algorithm,vs.prompt):
            prompt = vs.prompt
            if variant in messages.CONTROLS:
                prompt = messages.mutate(prompt,variant,messages.external_mu_group)
            elif variant in representatives.CONTROLS:
                prompt = representatives.mutate(prompt,variant)
            target = inputs/'vectors'/variant/algorithm; target.mkdir(parents=True)
            (target/vectors.PROMPT_FILE).write_text(json.dumps(prompt))
    # Reviewed Rust splits express gold relative to base + test_patch.
    # Reconstruct that tree before applying gold, as the candidate runner does.
    from pqc_bench.manual_splits import reviewed_split
    steps = ['cd /repo']
    if reviewed_split(row) is not None:
        (inputs/'test.patch').write_text(row['test_patch'])
        steps.append(f'{messages.APPLY_PATCH} /work/input/test.patch')
    steps.append(f'{messages.APPLY_PATCH} /work/input/gold.patch')
    steps += [f'{messages.APPLY_PATCH} /work/input/modification-{i}.patch' for i in range(len(patch_info))]
    for algorithm, driver in execution.items():
        steps += [f'mkdir -p $(dirname {driver.dest})',f'cp /acvp/drivers/{driver.source} {driver.dest}']
        for variant in variants(algorithm,loaded[algorithm].prompt):
            steps.append(f'echo {shlex.quote(algorithm+" "+variant)} >&2')
            prompt=f'/acvp/vectors/{variant}/{algorithm}/{vectors.PROMPT_FILE}'
            steps.append(f'{driver.command(prompt)} > /work/{variant}.{algorithm}.json')
    script=' && '.join(steps);(inputs/'container.sh').write_text(script+'\n')
    name='acvp-full-'+hashlib.sha256(str(root).encode()).hexdigest()[:12]
    mounts=['-v',f'{inputs/"drivers"}:/acvp/drivers:ro','-v',f'{inputs/"vectors"}:/acvp/vectors:ro',
            '-v',f'{root}:/work','-v',f'{messages.DEPS_DIR}:/acvp/deps:ro']
    print(f'DIAGNOSTIC {experiment.instance}: all published groups, {len(patch_info)} modification patches',flush=True)
    with (root/'build.log').open('w') as log:
        try:
            proc=subprocess.run(['docker','run','--rm','--name',name,'--network','none',*mounts,image,
                                 'sh','-c',script],stdout=log,stderr=log,timeout=args.timeout)
        except (subprocess.TimeoutExpired,KeyboardInterrupt):
            subprocess.run(['docker','rm','-f',name],capture_output=True);raise
    if proc.returncode:
        raise SystemExit(f'container failed; see {root/"build.log"}')
    counts={};failures=[];unexpected=[]
    for algorithm,vs in loaded.items():
        response=json.loads((root/f'main.{algorithm}.json').read_text())
        results=strict_grade(response,vs)
        failures += [dict(algorithm=algorithm,tgId=r.tg_id,tcId=r.tc_id,detail=r.detail) for r in results if not r.passed]
        driver=registered[algorithm]
        scope=set() if driver.unsupported_reason else messages.kept_groups(vs.prompt,driver.group_filter)
        counts[algorithm]=dict(published=vs.case_count,executed=len(results),passed=sum(r.passed for r in results),
                               failed=sum(not r.passed for r in results),excluded=0,
                               registered_total=sum(r.tg_id in scope for r in results),
                               registered_passed=sum(r.passed and r.tg_id in scope for r in results))
        if counts[algorithm]['failed'] != experiment.expected_failures.get(algorithm,0):
            unexpected.append(algorithm)
    msg_config=SimpleNamespace(algorithms=algorithms,out_of_reach=messages.external_mu_group)
    msg_counts,msg_failures=messages._grade_controls(msg_config,root)
    mu_algorithms=tuple(a for a,v in loaded.items() if any(g.get('externalMu') for g in v.prompt['testGroups']))
    mu_counts,mu_failures=representatives._grade_controls(SimpleNamespace(controlled=mu_algorithms),root)
    report=dict(instance_id=experiment.instance,experimental=True,
        scope='Diagnostic full corpus; not the official benchmark score.',checked_at=datetime.now(timezone.utc).isoformat(),
        implementation_modified=bool(patch_info),base_commit=base,image=image,
        image_id=subprocess.check_output(['docker','image','inspect','--format={{.Id}}',image],text=True).strip(),
        gold_patch_sha256=hashlib.sha256(gold.encode()).hexdigest(),modification_patches=patch_info,
        injected_drivers=injected,driver_overrides=experiment.driver_overrides,runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        experiment_script_sha256=hashlib.sha256(experiment.script.read_bytes()).hexdigest(),
        control_runner_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(messages.__file__),Path(representatives.__file__))},
        vectors_commits={a:vectors.commit_for(a) for a in algorithms},counts=counts,failures=failures,
        expected_failure_counts=experiment.expected_failures,unexpected_failure_sets=unexpected,
        controls={k:dict(v) for k,v in {**msg_counts,**mu_counts}.items()},control_failures=msg_failures+mu_failures)
    (root/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('instance_id','counts','controls','unexpected_failure_sets','control_failures')},indent=2))
    if unexpected or msg_failures or mu_failures:raise SystemExit(1)
    return report
