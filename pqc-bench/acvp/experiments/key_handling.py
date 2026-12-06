"""Shared runner for the key-handling modification experiments.

Diagnostic only: each experiment applies an instance's frozen gold patch, then a
modification patch from `acvp/patches/`, and runs that modified build against
the ML-KEM groups the registered driver leaves out because of how a key is
encoded, imported, exported or validated — not because of the message. Results
describe a *modified* implementation and are never the instance's conformance
score.

This is the third sibling of external_mu.py and internal_api.py. Those two share
one shape of problem, so they can share one control suite. Key handling does
not: a missing byte accessor, a rejected key encoding and an absent validity
check each need a different damaged input and a different right answer. Each
experiment therefore supplies two hooks:

    mutate(prompt, control) -> prompt
        the control's damaged prompt, restricted to the enabled groups

    check(control, mode, expected, actual) -> (passed, detail)
        whether one answer to a damaged case is the right one

What stays here is what makes a control worth recording at all: every control
answers every case it was given, exactly once; a duplicated or missing answer
fails the run; and a control that ends up checking nothing fails the run rather
than passing vacuously.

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

# Mount points inside the container, matching pqc_bench.acvp.service so a
# driver's registered command strings work here unchanged.
DRIVERS_MOUNT = '/acvp/drivers'
DEPS_MOUNT = '/acvp/deps'
VECTORS_MOUNT = '/acvp/vectors'
WORK_MOUNT = '/work'
APPLY_PATCH = 'git apply --whitespace=nowarn --ignore-whitespace'

MAIN = 'main'


def mode_of(algorithm: str) -> str:
    """'ML-KEM-encapDecap-FIPS203-tr1' -> 'encapDecap'."""
    return algorithm.split('-')[2]


def never(group: dict) -> bool:
    return False


@dataclass(frozen=True)
class Experiment:
    """One instance's key-handling modification experiment."""

    instance: str
    repo: str
    image: str
    patch: Path
    # Driver source path (relative to acvp/drivers/) -> transformation applied
    # to its text. Each transformation must change the text, or the run aborts:
    # a silently unmatched injection would grade the registered driver instead.
    injections: dict[str, Callable[[str], str]]
    algorithms: tuple[str, ...]
    # Groups the patch newly makes answerable. Controls are built from these.
    enabled: Callable[[dict], bool]
    # Groups the patch still cannot answer: counted as left out, never graded.
    out_of_reach: Callable[[dict], bool] = never
    # Control name -> the algorithms it applies to.
    controls: dict[str, tuple[str, ...]] = field(default_factory=dict)
    mutate: Callable[[dict, str], dict] | None = None
    check: Callable[[str, str, dict, dict], tuple[bool, str]] | None = None
    # Command strings for an algorithm whose registry entry is registered
    # unsupported and therefore carries none. Recorded in the evidence, because
    # it is part of the difference between the scored run and this one.
    registry_overrides: dict[str, dict[str, str]] = field(default_factory=dict)
    script: Path = field(default_factory=lambda: Path(sys.argv[0]).resolve())

    def controls_for(self, algorithm: str) -> tuple[str, ...]:
        return tuple(name for name, algorithms in self.controls.items()
                     if algorithm in algorithms)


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


def enabled_cases(experiment: Experiment, prompt: dict) -> set[tuple[int, int]]:
    return {(g['tgId'], t['tcId']) for g in prompt.get('testGroups', [])
            if experiment.enabled(g) for t in g['tests']}


def keep_enabled(experiment: Experiment, prompt: dict) -> dict:
    """The prompt reduced to the enabled groups, for a control to damage."""
    groups = [group for group in prompt.get('testGroups', [])
              if experiment.enabled(group)]
    return dict(prompt, testGroups=groups)


def _driver_for(experiment: Experiment, algorithm: str):
    driver = drivers_mod.get_driver(experiment.repo, algorithm)
    override = experiment.registry_overrides.get(algorithm)
    if override is None:
        return driver
    from dataclasses import replace
    return replace(driver, **override)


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
        for control in experiment.controls_for(algorithm):
            assert experiment.mutate is not None
            target = root / control / algorithm
            target.mkdir(parents=True)
            damaged = experiment.mutate(
                keep_enabled(experiment, vector_set.prompt), control)
            if (enabled_cases(experiment, damaged)
                    != enabled_cases(experiment, vector_set.prompt)):
                raise SystemExit(f'{control} {algorithm}: a control must keep '
                                 'every enabled case')
            (target / vectors.PROMPT_FILE).write_text(json.dumps(damaged))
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
        for variant in (MAIN, *experiment.controls_for(algorithm)):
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
    """Grade every group the modified build answers; count the rest as left out."""
    counts: dict[str, Counter] = {}
    failures: list[dict] = []
    for algorithm in experiment.algorithms:
        mode = mode_of(algorithm)
        vector_set = vectors.load(algorithm)
        response = json.loads((root / f'{MAIN}.{algorithm}.json').read_text())
        registered = kept_groups(prompts[algorithm],
                                 registry_drivers[algorithm].group_filter)
        labels = {}
        for group in prompts[algorithm]['testGroups']:
            if experiment.out_of_reach(group):
                counts.setdefault(f'still_excluded_{mode}', Counter())[
                    'total'] += len(group['tests'])
                continue
            if experiment.enabled(group):
                labels[group['tgId']] = f'enabled_{mode}'
            elif group['tgId'] in registered:
                labels[group['tgId']] = f'registered_scope_{mode}'
            else:
                labels[group['tgId']] = f'other_group_{mode}'
        for result in grading.grade(response, vector_set.expected_results,
                                    only_groups=set(labels)):
            label = labels[result.tg_id]
            count = counts.setdefault(label, Counter())
            count['total'] += 1
            count['passed'] += result.passed
            if not result.passed:
                failures.append(dict(label=label, algorithm=algorithm,
                                     tgId=result.tg_id, tcId=result.tc_id,
                                     detail=result.detail))
    return counts, failures


def _grade_controls(experiment: Experiment, root: Path) -> tuple[dict, list]:
    """Require complete answers and let the experiment say what a right one is."""
    counts: dict[str, Counter] = {}
    failures: list[dict] = []
    for algorithm in experiment.algorithms:
        controls = experiment.controls_for(algorithm)
        if not controls:
            continue
        assert experiment.check is not None
        mode = mode_of(algorithm)
        vector_set = vectors.load(algorithm)
        controlled = enabled_cases(experiment, vector_set.prompt)
        truth = {(g['tgId'], t['tcId']): t
                 for g in vector_set.expected_results['testGroups']
                 for t in g['tests'] if (g['tgId'], t['tcId']) in controlled}
        if not controlled or truth.keys() != controlled:
            raise SystemExit(f'{algorithm}: controls need complete expected results')
        for control in controls:
            answers = _answers(root / f'{control}.{algorithm}.json')
            label = f'{control}_{mode}'
            # Derive coverage from the prompt, not the responses. In particular,
            # dropping all but one answer must not shrink a control's denominator.
            if answers.keys() != controlled:
                missing = sorted(controlled - answers.keys())
                extra = sorted(answers.keys() - controlled)
                raise SystemExit(f'{label}: missing answers {missing}; '
                                 f'unexpected answers {extra}')
            for key, expected in sorted(truth.items()):
                passed, detail = experiment.check(control, mode, expected,
                                                  answers[key])
                if passed is None:
                    continue  # This case establishes nothing for this control.
                count = counts.setdefault(label, Counter())
                count['total'] += 1
                count['passed'] += bool(passed)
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
    parser.add_argument('--timeout', type=int, default=3600)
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

    registry_drivers = {algorithm: _driver_for(experiment, algorithm)
                        for algorithm in experiment.algorithms}
    script = _container_script(experiment, registry_drivers)
    (inputs / 'container.sh').write_text(script + '\n')

    mounts = ['-v', f'{inputs / "drivers"}:{DRIVERS_MOUNT}:ro',
              '-v', f'{inputs / "vectors"}:{VECTORS_MOUNT}:ro',
              '-v', f'{root}:{WORK_MOUNT}']
    if DEPS_DIR.is_dir():
        mounts += ['-v', f'{DEPS_DIR}:{DEPS_MOUNT}:ro']
    name = 'acvp-keys-' + hashlib.sha256(str(root).encode()).hexdigest()[:12]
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
        scope=('Modified build with the patched key handling; '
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
        registry_overrides=experiment.registry_overrides,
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
