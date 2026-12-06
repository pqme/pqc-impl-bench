"""Shared runner for the external-mu modification experiments.

Diagnostic only: each experiment applies an instance's frozen gold patch, then a
modification patch from `acvp/patches/`, and runs that modified build against
every published ML-DSA group — including the `externalMu = true` groups the
registered driver excludes. Results describe a *modified* implementation and are
never the instance's conformance score.

The registered driver is reused as-is: its own `build`/`run`/`dest` strings come
from `acvp/drivers/<repo>.toml`, and only the source files named by the
injections are rewritten. That keeps the delta between the scored driver and the
experimental one to a transformation this module can print.

Three input controls guard against the experiment measuring nothing:

    changed_mu      flipping one bit of mu must produce a different, correctly
                    sized hex signature and make a valid signature verify false
    short_mu        a 63-byte mu must yield an empty signature and false verdict
    empty_mu        an empty mu must yield an empty signature and false verdict

Every control must answer every supplied case exactly once. Missing answers
are harness failures, never successful refusals.

Expected results stay on the host; the container only ever sees prompts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Callable

BENCH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BENCH))
from pqc_bench.acvp import drivers as drivers_mod  # noqa: E402
from pqc_bench.acvp import grading, vectors  # noqa: E402

MANIFEST = BENCH / 'instances.direct_pqc.implementations.nist_standard.jsonl'
DRIVERS_DIR = BENCH / 'acvp/drivers'
DEPS_DIR = BENCH / 'acvp/deps'
ALGORITHMS = ('ML-DSA-keyGen-FIPS204', 'ML-DSA-sigGen-FIPS204', 'ML-DSA-sigVer-FIPS204')

# Mount points inside the container, matching pqc_bench.acvp.service so a
# driver's registered command strings work here unchanged.
DRIVERS_MOUNT = '/acvp/drivers'
DEPS_MOUNT = '/acvp/deps'
VECTORS_MOUNT = '/acvp/vectors'
WORK_MOUNT = '/work'
APPLY_PATCH = 'git apply --whitespace=nowarn --ignore-whitespace'

MAIN = 'main'
CONTROLS = ('changed_mu', 'short_mu', 'empty_mu')


@dataclass(frozen=True)
class Experiment:
    """One instance's modification experiment."""

    instance: str
    repo: str
    image: str
    patch: Path
    # Driver source path (relative to acvp/drivers/) -> transformation applied
    # to its text. Each transformation must change the text, or the run aborts:
    # a silently unmatched injection would grade the registered driver instead.
    injections: dict[str, Callable[[str], str]]
    algorithms: tuple[str, ...] = ALGORITHMS
    # Vector sets whose driver cannot answer the control prompts at all, e.g.
    # keyGen, which has no mu.
    controlled: tuple[str, ...] = ('ML-DSA-sigGen-FIPS204', 'ML-DSA-sigVer-FIPS204')
    script: Path = field(default_factory=lambda: Path(sys.argv[0]).resolve())


def mode_of(algorithm: str) -> str:
    return algorithm.split('-')[2]


def external_mu_group(group: dict) -> bool:
    return bool(group.get('externalMu'))


def kept_groups(prompt: dict, group_filter: dict) -> set[int]:
    """tgIds the registered driver claims, by the registered filter's own rule."""
    if not group_filter:
        return {g['tgId'] for g in prompt.get('testGroups', [])}
    keep = set()
    for group in prompt.get('testGroups', []):
        if all(group.get(attribute, drivers_mod.MISSING_GROUP_ATTRIBUTE) in allowed
               for attribute, allowed in group_filter.items()):
            keep.add(group['tgId'])
    return keep


def mutate(prompt: dict, control: str) -> dict:
    """An external-mu-only prompt whose mu is damaged in a known way."""
    groups = []
    for group in prompt.get('testGroups', []):
        if not external_mu_group(group):
            continue
        tests = []
        for test in group['tests']:
            mu = bytes.fromhex(test['mu'])
            if len(mu) != 64:
                raise ValueError(f"tcId {test['tcId']}: mu is {len(mu)} bytes")
            if control == 'changed_mu':
                mu = bytes([mu[0] ^ 1]) + mu[1:]
            elif control == 'short_mu':
                mu = mu[:63]
            elif control == 'empty_mu':
                mu = b''
            else:
                raise ValueError(control)
            tests.append(dict(test, mu=mu.hex()))
        groups.append(dict(group, tests=tests))
    return dict(prompt, testGroups=groups)


def _stage_drivers(experiment: Experiment, destination: Path) -> dict[str, str]:
    """Copy acvp/drivers and apply the injections; return their diff summary."""
    shutil.copytree(DRIVERS_DIR, destination)
    applied = {}
    for relative, transform in experiment.injections.items():
        path = destination / relative
        original = path.read_text()
        injected = transform(original)
        if injected == original:
            raise SystemExit(f'injection for {relative} changed nothing')
        path.write_text(injected)
        applied[relative] = hashlib.sha256(injected.encode()).hexdigest()
    return applied


def _stage_prompts(experiment: Experiment, root: Path) -> dict[str, dict]:
    """Prompt-only vector directories, one per variant. Answers stay on the host."""
    prompts = {}
    for algorithm in experiment.algorithms:
        vector_set = vectors.load(algorithm)
        prompts[algorithm] = vector_set.prompt
        target = root / MAIN / algorithm
        target.mkdir(parents=True)
        shutil.copyfile(vector_set.directory / vectors.PROMPT_FILE,
                        target / vectors.PROMPT_FILE)
        if algorithm not in experiment.controlled:
            continue
        for control in CONTROLS:
            target = root / control / algorithm
            target.mkdir(parents=True)
            (target / vectors.PROMPT_FILE).write_text(
                json.dumps(mutate(vector_set.prompt, control)))
    return prompts


def _container_script(experiment: Experiment, registry_drivers: dict) -> str:
    gold = f'{APPLY_PATCH} {WORK_MOUNT}/input/gold.patch'
    if any(d.relax_gold_patch_context for d in registry_drivers.values()):
        # Same context-free retry the scored runner grants this instance; see
        # Driver.relax_gold_patch_context. The modification patch is never
        # relaxed, so a drifted hunk in it fails the run.
        gold = f'{{ {gold} || {APPLY_PATCH} -C0 {WORK_MOUNT}/input/gold.patch; }}'
    steps = ['cd /repo', gold,
             f'{APPLY_PATCH} {WORK_MOUNT}/input/modification.patch']
    for algorithm, driver in registry_drivers.items():
        steps.append(f'mkdir -p $(dirname {driver.dest})')
        steps.append(f'cp {DRIVERS_MOUNT}/{driver.source} {driver.dest}')
        variants = [MAIN]
        if algorithm in experiment.controlled:
            variants += list(CONTROLS)
        for variant in variants:
            prompt = f'{VECTORS_MOUNT}/{variant}/{algorithm}/{vectors.PROMPT_FILE}'
            out = f'{WORK_MOUNT}/{variant}.{algorithm}.json'
            steps.append(f'{driver.command(prompt)} > {out}')
    return ' && '.join(steps)


def _answers(path: Path) -> dict[tuple[int, int], dict]:
    document = json.loads(path.read_text())
    reason = grading.not_run_reason(document)
    if reason:
        raise SystemExit(f'{path.name}: driver reported NOT_RUN ({reason})')
    flat = {}
    for group in document['testGroups']:
        for test in group['tests']:
            key = (group['tgId'], test['tcId'])
            if any(type(value) is not int for value in key):
                raise SystemExit(f'{path.name}: case identifiers must be integers')
            if key in flat:
                raise SystemExit(f'{path.name}: duplicate answer for {key}')
            flat[key] = test
    return flat


def _grade_main(experiment: Experiment, root: Path, prompts: dict,
                registry_drivers: dict) -> tuple[dict, list]:
    """Grade the full published scope of the modified build."""
    counts: dict[str, Counter] = {}
    failures: list[dict] = []
    for algorithm in experiment.algorithms:
        mode = mode_of(algorithm)
        vector_set = vectors.load(algorithm)
        response = json.loads((root / f'{MAIN}.{algorithm}.json').read_text())
        registered = kept_groups(prompts[algorithm],
                                 registry_drivers[algorithm].group_filter)
        external = {g['tgId'] for g in prompts[algorithm]['testGroups']
                    if external_mu_group(g)}
        for result in grading.grade(response, vector_set.expected_results):
            if result.tg_id in external:
                label = f'external_mu_{mode}'
            elif result.tg_id in registered:
                label = f'registered_scope_{mode}'
            else:
                label = f'other_group_{mode}'
            count = counts.setdefault(label, Counter())
            count['total'] += 1
            count['passed'] += result.passed
            if not result.passed:
                failures.append(dict(label=label, algorithm=algorithm,
                                     tgId=result.tg_id, tcId=result.tc_id,
                                     detail=result.detail))
    return counts, failures


def _grade_controls(experiment: Experiment, root: Path) -> tuple[dict, list]:
    """Require complete answers, successful changed-mu signing and explicit refusals."""
    counts: dict[str, Counter] = {}
    failures: list[dict] = []
    for algorithm in experiment.controlled:
        mode = mode_of(algorithm)
        vector_set = vectors.load(algorithm)
        controlled_cases = {(g['tgId'], t['tcId'])
                            for g in vector_set.prompt['testGroups']
                            if external_mu_group(g) for t in g['tests']}
        truth = {(g['tgId'], t['tcId']): t
                 for g in vector_set.expected_results['testGroups']
                 for t in g['tests'] if (g['tgId'], t['tcId']) in controlled_cases}
        if not controlled_cases or truth.keys() != controlled_cases:
            raise SystemExit(f'{algorithm}: external-mu controls need complete expected results')
        for control in CONTROLS:
            answers = _answers(root / f'{control}.{algorithm}.json')
            label = f'{control}_{mode}'
            # Derive coverage from the prompt, not the responses. In particular,
            # dropping all but one answer must not shrink a control's denominator.
            if answers.keys() != controlled_cases:
                missing = sorted(controlled_cases - answers.keys())
                extra = sorted(answers.keys() - controlled_cases)
                raise SystemExit(f'{label}: missing answers {missing}; unexpected answers {extra}')
            for key, expected in sorted(truth.items()):
                actual = answers[key]
                if mode == 'sigGen':
                    signature = actual.get('signature')
                    if control == 'changed_mu':
                        passed = (isinstance(signature, str)
                                  and len(signature) == len(expected['signature'])
                                  and bool(signature)
                                  and all(c in '0123456789abcdefABCDEF' for c in signature)
                                  and signature.lower() != expected['signature'].lower())
                        detail = 'changed mu must produce a different, correctly sized hex signature'
                    else:
                        passed = signature == ''
                        detail = 'malformed mu must be refused with an explicit empty signature'
                else:
                    if type(actual.get('testPassed')) is not bool:
                        raise SystemExit(f'{label}: {key} must return a boolean verdict')
                    if control == 'changed_mu' and not expected['testPassed']:
                        # Still require an answer, but only originally valid
                        # signatures establish that changing mu breaks verification.
                        continue
                    passed = actual['testPassed'] is False
                    detail = 'changed or malformed mu must not verify'
                count = counts.setdefault(label, Counter())
                count['total'] += 1
                count['passed'] += passed
                if not passed:
                    failures.append(dict(label=label, algorithm=algorithm,
                                         tgId=key[0], tcId=key[1], detail=detail))
            if label not in counts:
                raise SystemExit(f'{label}: no cases checked; controls are required')
    return counts, failures


def run(experiment: Experiment, argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--manifest', type=Path, default=MANIFEST)
    parser.add_argument('--image', default=experiment.image)
    parser.add_argument('--timeout', type=int, default=1800)
    args = parser.parse_args(argv)

    root = args.output_dir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    inputs = root / 'input'
    inputs.mkdir()

    with args.manifest.open() as f:
        row = next(obj for line in f if line.strip()
                   if (obj := json.loads(line))['instance_id'] == experiment.instance)
    gold = row['patch']
    modification = experiment.patch.read_text()
    (inputs / 'gold.patch').write_text(gold)
    (inputs / 'modification.patch').write_text(modification)
    injected = _stage_drivers(experiment, inputs / 'drivers')
    prompts = _stage_prompts(experiment, inputs / 'vectors')

    registry_drivers = {algorithm: drivers_mod.get_driver(experiment.repo, algorithm)
                        for algorithm in experiment.algorithms}
    script = _container_script(experiment, registry_drivers)
    (inputs / 'container.sh').write_text(script + '\n')

    mounts = ['-v', f'{inputs / "drivers"}:{DRIVERS_MOUNT}:ro',
              '-v', f'{inputs / "vectors"}:{VECTORS_MOUNT}:ro',
              '-v', f'{root}:{WORK_MOUNT}']
    if DEPS_DIR.is_dir():
        mounts += ['-v', f'{DEPS_DIR}:{DEPS_MOUNT}:ro']
    name = 'acvp-mu-' + hashlib.sha256(str(root).encode()).hexdigest()[:12]
    print(f'EXPERIMENTAL modified build of {experiment.instance}', flush=True)
    with (root / 'build.log').open('w') as err:
        try:
            completed = subprocess.run(
                ['docker', 'run', '--rm', '--name', name, '--network', 'none',
                 *mounts, args.image, 'sh', '-c', script],
                stdout=err, stderr=err, timeout=args.timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
            raise
    if completed.returncode:
        raise SystemExit(f'container failed; see {root / "build.log"}')

    counts, failures = _grade_main(experiment, root, prompts, registry_drivers)
    control_counts, control_failures = _grade_controls(experiment, root)
    counts.update(control_counts)
    failures += control_failures

    report = dict(
        instance_id=experiment.instance, experimental=True,
        scope=('Modified build with external-mu entry points; '
               'NOT frozen gold conformance.'),
        checked_at=datetime.now(timezone.utc).isoformat(), image=args.image,
        image_id=subprocess.check_output(
            ['docker', 'image', 'inspect', '--format={{.Id}}', args.image],
            text=True).strip(),
        base_commit=row['base_commit'],
        gold_patch_sha256=hashlib.sha256(gold.encode()).hexdigest(),
        acvp_patch=experiment.patch.relative_to(BENCH).as_posix(),
        patch_sha256=hashlib.sha256(modification.encode()).hexdigest(),
        injected_drivers=injected,
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        experiment_script_sha256=hashlib.sha256(
            experiment.script.read_bytes()).hexdigest(),
        vectors_commits={a: vectors.commit_for(a) for a in experiment.algorithms},
        counts={k: dict(v) for k, v in sorted(counts.items())}, failures=failures)
    (root / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    if failures:
        raise SystemExit(1)
    return report
