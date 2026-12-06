"""Recover the exact candidate export and a compact, independently countable projection."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(directory):
    evidence=json.loads((ROOT/'replication/results/stats_tables_evidence.json').read_text())
    manifest=json.loads((directory/'manifest.json').read_text())
    candidates=set();merged=set()
    projection=directory/'candidate-membership.jsonl.gz'
    if hashlib.file_digest(projection.open('rb'),'sha256').hexdigest()!=manifest['files'][projection.name]:
        raise ValueError('membership projection hash mismatch')
    with gzip.open(projection,'rt') as stream:
        for line in stream:
            r=json.loads(line);key=(r['repo'],r['number'])
            if key in candidates:raise ValueError('duplicate candidate')
            candidates.add(key)
            if r['mergedAt'] is not None:merged.add(key)
    assert len(candidates)==evidence['summary']['closed_pr_records']
    assert len(merged)==evidence['summary']['github_recorded_merges']
    for r in evidence['selected_pr_membership']:
        key=(r['repo'],r['pr'])
        assert key in candidates
        assert (key in merged)==r['github_recorded_merge']
    return {'status':'passed','closed_pr_records':len(candidates),'github_recorded_merges':len(merged),
            'selected_prs':len({(r['repo'],r['pr']) for r in evidence['selected_pr_membership']})}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path)
    parser.add_argument('--verify',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.verify:
        print(json.dumps(verify(args.verify),indent=2));return
    if not args.source or not args.output:parser.error('--source and --output are required to package')
    evidence=json.loads((ROOT/'replication/results/stats_tables_evidence.json').read_text())
    prefix='data/new_data/nist_standard_closed_20261114/'
    args.output.mkdir(parents=True,exist_ok=True)
    counts={'closed_pr_records':0,'github_recorded_merges':0}
    seen=set(); digest=hashlib.sha256()
    raw_archive=args.output/'candidates.jsonl.gz'
    compact=args.output/'candidate-membership.jsonl.gz'
    with (args.source/'candidates.jsonl').open('rb') as src, gzip.open(raw_archive,'xb',compresslevel=3) as archive, gzip.open(compact,'xt') as projection:
        for line in src:
            digest.update(line); archive.write(line)
            row=json.loads(line); key=(row['repo'],row['number'])
            if key in seen: raise ValueError(f'duplicate candidate: {key}')
            seen.add(key)
            merged=row.get('mergedAt') is not None
            counts['closed_pr_records']+=1;counts['github_recorded_merges']+=merged
            projection.write(json.dumps({'repo':key[0],'number':key[1],'mergedAt':row.get('mergedAt')})+'\n')
    if digest.hexdigest()!=evidence['source_sha256'][prefix+'candidates.jsonl']:
        raise ValueError('original export hash differs from frozen evidence')
    for k,v in counts.items():
        if v!=evidence['summary'][k]:raise ValueError(f'count differs: {k}')
    for r in evidence['selected_pr_membership']:
        if (r['repo'],r['pr']) not in seen:raise ValueError('selected PR absent')
    raw=(args.source/'run.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=evidence['source_sha256'][prefix+'run.json']:
        raise ValueError('search configuration hash differs')
    run=json.loads(raw)
    # Public search parameters; omit machine/user paths, PIDs, shell command and commit identity.
    config={k:v for k,v in run.items() if k in ['started_at_utc','keyword_profile','pr_state','keywords','date_field','since','until','search_fields','selection_filters','count_unit']}
    (args.output/'search-config.json').write_text(json.dumps(config,indent=2)+'\n')
    report={'counts':counts,'original_sha256':digest.hexdigest(),'original_run_sha256':hashlib.sha256(raw).hexdigest(),
            'selected_prs':len({(r['repo'],r['pr']) for r in evidence['selected_pr_membership']}),
            'files':{p.name:hashlib.file_digest(p.open('rb'),'sha256').hexdigest() for p in [raw_archive,compact,args.output/'search-config.json']}}
    (args.output/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
