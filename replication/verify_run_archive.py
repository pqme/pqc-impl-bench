"""Verify every packaged run file, all selected patches, and the frozen aggregate linkage."""
import argparse
import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(path):
    entries = {}
    manifest = None
    with tarfile.open(path,'r|gz') as archive:
        for member in archive:
            if not member.isfile() or member.name.startswith('/') or '..' in Path(member.name).parts:
                raise ValueError(f'unsafe archive member: {member.name}')
            if member.name in entries:raise ValueError(f'duplicate member: {member.name}')
            stream=archive.extractfile(member)
            if member.name=='RUNS_MANIFEST.json':
                if manifest is not None:raise ValueError('duplicate manifest')
                manifest=json.load(stream)
            else:
                entries[member.name]=(hashlib.file_digest(stream,'sha256').hexdigest(),member.size)
    if manifest is None:raise ValueError('missing manifest')
    expected={r['path']:(r['sha256'],r['bytes']) for r in manifest['files']}
    if len(expected)!=len(manifest['files']) or entries!=expected:raise ValueError('archive content differs from manifest')
    source_hashes={r['path']:r['source_sha256'] for r in manifest['files']}
    frozen=json.loads((ROOT/'replication/results/paper_results.json').read_text())
    for a in frozen['attempts']:
        for s in a['sources']:
            if source_hashes.get(s['path'])!=s['sha256']:raise ValueError('frozen source mismatch')
        pred=next(s['path'] for s in a['sources'] if s['path'].endswith('/prediction.json'))
        patch=str(Path(pred).with_name('model.patch'))
        if entries[patch][0]!=a['model_patch_sha256']:raise ValueError('model patch changed')
    if manifest['attempts']!=len(frozen['attempts']):raise ValueError('attempt count mismatch')
    return {'status':'passed','attempts':len(frozen['attempts']),'files':len(entries),'patches_byte_identical':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.archive),indent=2))

if __name__=='__main__':main()
