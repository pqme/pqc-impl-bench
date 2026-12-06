"""Shared runner for the internal-interface modification experiments.

Diagnostic only: each experiment applies an instance's frozen gold patch, then
a modification patch from `acvp/patches/`, and runs that modified build against
the groups whose *message input* the registered driver cannot reach — the
`signatureInterface = "internal"` groups that supply M' itself, and the
pre-hash groups whose M' the driver can now compose. It serves both FIPS 204
and FIPS 205, which pose the same problem: the implementation builds M' from a
context string and will not take one ready-made. Results describe a *modified*
implementation and are never the instance's conformance score.

This is the sibling of external_mu.py. The two differ in what the patch makes
reachable, and therefore in what a useful control is. An external-mu entry
point takes a fixed 64-byte message representative, so damaging it must be
refused outright. An internal entry point takes a message of any length, so
there is nothing to refuse: the controls instead change the message and require
the answer to change with it.

    changed_message     flipping one bit of the message must produce a
                        different, correctly sized hex signature, and must
                        make an otherwise valid signature verify false
    empty_message       an empty message must still sign, and must not verify
                        against a signature made over the published message
    damaged_signature   flipping one bit of the signature must verify false
                        (sigVer only; sigGen has no signature to damage)

Every control must answer every supplied case exactly once. Missing answers are
harness failures, never successful refusals.

A sigVer verdict is only checked for the cases NIST published as valid. ACVP
builds its invalid cases by damaging one of the inputs without saying which,
and a control that damages the same input again can land back on the signed
one: flipping bit 0 of the message turns two published invalid cases valid.
Those cases must still be answered, but they establish nothing.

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
# keyGen has no message, so no internal interface and no control to apply.
ALGORITHMS = ('ML-DSA-sigGen-FIPS204', 'ML-DSA-sigVer-FIPS204')

# Mount points inside the container, matching pqc_bench.acvp.service so a
# driver's registered command strings work here unchanged.
DRIVERS_MOUNT = '/acvp/drivers'
DEPS_MOUNT = '/acvp/deps'
VECTORS_MOUNT = '/acvp/vectors'
WORK_MOUNT = '/work'
APPLY_PATCH = 'git apply --whitespace=nowarn --ignore-whitespace'

MAIN = 'main'
# Control -> the modes it applies to. Keyed in the order they are reported.
CONTROLS = {
    'changed_message': ('sigGen', 'sigVer'),
    'empty_message': ('sigGen', 'sigVer'),
    'damaged_signature': ('sigVer',),
}


def mode_of(algorithm: str) -> str:
    return algorithm.split('-')[2]


def external_mu_group(group: dict) -> bool:
    return bool(group.get('externalMu'))


def enabled_group(group: dict, out_of_reach: Callable[[dict], bool]) -> bool:
    """True for the groups whose message input the patch makes reachable.

    Two shapes qualify. An internal group supplies M' as its `message`. A
    pre-hash group supplies the pre-hash input, from which M' can be composed.
    Whatever the experiment declares out of reach is excluded first, so a
    group the patched build still cannot answer never becomes a control.
    """
    if out_of_reach(group):
        return False
    return (group.get('signatureInterface') == 'internal'
            or group.get('preHash') == 'preHash')


@dataclass(frozen=True)
class Experiment:
    """One instance's internal-interface modification experiment."""

    instance: str
    repo: str
    image: str
    patch: Path
    # Driver source path (relative to acvp/drivers/) -> transformation applied
    # to its text. Each transformation must change the text, or the run aborts:
    # a silently unmatched injection would grade the registered driver instead.
    injections: dict[str, Callable[[str], str]]
    algorithms: tuple[str, ...] = ALGORITHMS
    # Groups the modification patch still cannot answer. They are reported as
    # left out rather than graded, and no control is built from them. The
    # default covers the ML-DSA case: a ready-made 64-byte representative,
    # which belongs to external_mu.py.
    out_of_reach: Callable[[dict], bool] = external_mu_group
    script: Path = field(default_factory=lambda: Path(sys.argv[0]).resolve())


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


def mutate(prompt: dict, control: str,
           out_of_reach: Callable[[dict], bool]) -> dict:
    """An internal-interface-only prompt damaged in one known way."""
    groups = []
    for group in prompt.get('testGroups', []):
        if not enabled_group(group, out_of_reach):
            continue
        tests = []
        for test in group['tests']:
            if control == 'damaged_signature':
                field_name = 'signature'
            else:
                field_name = 'message'
            raw = bytes.fromhex(test[field_name])
            if not raw:
                raise ValueError(f"tcId {test['tcId']}: {field_name} is empty, "
                                 'so damaging it proves nothing')
            if control == 'changed_message':
                raw = bytes([raw[0] ^ 1]) + raw[1:]
            elif control == 'empty_message':
                raw = b''
            elif control == 'damaged_signature':
                raw = bytes([raw[0] ^ 1]) + raw[1:]
            else:
                raise ValueError(control)
            tests.append(dict(test, **{field_name: raw.hex()}))
        groups.append(dict(group, tests=tests))
    return dict(prompt, testGroups=groups)


def controls_for(algorithm: str) -> tuple[str, ...]:
    mode = mode_of(algorithm)
    return tuple(name for name, modes in CONTROLS.items() if mode in modes)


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
        for control in controls_for(algorithm):
            target = root / control / algorithm
            target.mkdir(parents=True)
            (target / vectors.PROMPT_FILE).write_text(
                json.dumps(mutate(vector_set.prompt, control,
                                  experiment.out_of_reach)))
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
        for variant in (MAIN, *controls_for(algorithm)):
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
                # Out of the patch's reach: still excluded on the modified
                # build, counted but not graded.
                counts.setdefault(f'still_excluded_{mode}', Counter())[
                    'total'] += len(group['tests'])
                continue
            if group.get('signatureInterface') == 'internal':
                labels[group['tgId']] = f'internal_interface_{mode}'
            elif group.get('preHash') == 'preHash':
                labels[group['tgId']] = f'pre_hash_{mode}'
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
    """Require complete answers, and an answer that moved with the input."""
    counts: dict[str, Counter] = {}
    failures: list[dict] = []
    for algorithm in experiment.algorithms:
        if not controls_for(algorithm):
            continue  # keyGen has no message to damage.
        mode = mode_of(algorithm)
        vector_set = vectors.load(algorithm)
        controlled_cases = {(g['tgId'], t['tcId'])
                            for g in vector_set.prompt['testGroups']
                            if enabled_group(g, experiment.out_of_reach)
                            for t in g['tests']}
        truth = {(g['tgId'], t['tcId']): t
                 for g in vector_set.expected_results['testGroups']
                 for t in g['tests'] if (g['tgId'], t['tcId']) in controlled_cases}
        if not controlled_cases or truth.keys() != controlled_cases:
            raise SystemExit(f'{algorithm}: internal-interface controls need '
                             'complete expected results')
        for control in controls_for(algorithm):
            answers = _answers(root / f'{control}.{algorithm}.json')
            label = f'{control}_{mode}'
            # Derive coverage from the prompt, not the responses. In particular,
            # dropping all but one answer must not shrink a control's denominator.
            if answers.keys() != controlled_cases:
                missing = sorted(controlled_cases - answers.keys())
                extra = sorted(answers.keys() - controlled_cases)
                raise SystemExit(f'{label}: missing answers {missing}; '
                                 f'unexpected answers {extra}')
            for key, expected in sorted(truth.items()):
                actual = answers[key]
                if mode == 'sigGen':
                    signature = actual.get('signature')
                    passed = (isinstance(signature, str)
                              and len(signature) == len(expected['signature'])
                              and bool(signature)
                              and all(c in '0123456789abcdefABCDEF' for c in signature)
                              and signature.lower() != expected['signature'].lower())
                    detail = ('a changed message must still sign, and must not '
                              'reproduce the published signature')
                else:
                    if type(actual.get('testPassed')) is not bool:
                        raise SystemExit(f'{label}: {key} must return a boolean verdict')
                    if not expected['testPassed']:
                        # Still require an answer, but only an originally valid
                        # signature establishes that the verdict tracks the
                        # input. See the module docstring: damaging an input
                        # ACVP had already damaged can undo it.
                        continue
                    passed = actual['testPassed'] is False
                    detail = 'a changed message or damaged signature must not verify'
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
    name = 'acvp-internal-' + hashlib.sha256(str(root).encode()).hexdigest()[:12]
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
        scope=('Modified build with public internal-interface entry points; '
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
