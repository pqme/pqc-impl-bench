"""Negative calibration: change seeds, retain NIST's original expected signatures."""
import argparse
from dataclasses import replace
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pqc_bench.acvp import candidate

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image")
    args = parser.parse_args()
    iid = args.instance_id
    if iid not in candidate.PROFILES or not candidate.PROFILES[iid].seed_adapter:
        parser.error("instance has not enabled its TR1 seed adapter")
    bench = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    directory = output / "mutated-vectors"
    directory.mkdir()
    algorithm = 'ML-DSA-sigGen-FIPS204-tr1'
    target = directory/algorithm
    target.mkdir(exist_ok=True)
    source = bench/'acvp/vectors'/algorithm
    prompt = json.loads((source/'prompt.json').read_text())
    changed = 0
    for group in prompt['testGroups']:
        if group['keyFormat'] == 'seed':
            for test in group['tests']:
                seed = bytearray.fromhex(test['seed'])
                seed[0] ^= 1
                test['seed'] = seed.hex()
                changed += 1
    assert changed == 360
    (target/'prompt.json').write_text(json.dumps(prompt))
    shutil.copyfile(source/'expectedResults.json',target/'expectedResults.json')
    manifest = json.loads((bench/'acvp/vectors/manifest.json').read_text())
    entry = manifest['vector_sets'][algorithm]
    entry['files']['prompt.json'] = 'sha256:'+hashlib.sha256((target/'prompt.json').read_bytes()).hexdigest()
    (directory/'manifest.json').write_text(json.dumps({'vector_sets':{algorithm:entry}}))
    with (bench/'instances.jsonl').open() as f:
        row = next(r for r in map(json.loads,f) if r['instance_id']==iid)
    # Only exercise TR1 in this negative control; the unmodified full run covers
    # the other three sets. Altered vector digests are isolated to this directory.
    profile = replace(candidate.PROFILES[iid],families=())
    result = candidate.grade_candidate(
        instance_id=iid, row=row, image=args.image or row['pqc_bench']['execution']['base_image'],
        output=output/'run',
        patches=candidate.gold_plus_acvp_patches(row),mode='negative-control-seed-bit-flip',
        gold_reference=True,vectors_dir=directory,profile=profile,timeout=7200)
    states = {(c['tgId'],c['tcId']):c['passed'] for v in result['vector_sets'] for c in v['cases']}
    for group in prompt['testGroups']:
        for test in group['tests']:
            assert states.get((group['tgId'],test['tcId'])) is (group['keyFormat']=='expanded'), (group['tgId'],test['tcId'])
    assert result['passed_total']==360 and result['failed_total']==360
    assert result['not_run_total']==result['errored_total']==0
    (output/'control.json').write_text(json.dumps({'instance_id': iid, 'kind': 'seed-bit-flip', 'changed_seed_cases': changed, 'seed_cases_failed': 360, 'expanded_cases_passed': 360, 'report': 'run/report.json'}, indent=2)+'\n')
    print(iid, 'negative control verified: all 360 changed-seed cases fail; all 360 expanded-key cases pass')


if __name__ == "__main__":
    main()
