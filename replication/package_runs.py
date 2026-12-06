"""Package exactly the frozen paper attempts; redact local identifiers and credentials.

Model patches and grading verdicts are never rewritten. Redaction counts and original
hashes are retained per file. The output is local review material, not auto-published.
"""
import argparse
import gzip
import hashlib
import io
import json
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(rb'(?:sk-or-v1-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|hf_[A-Za-z0-9]{34}\b)')
LOCAL = re.compile(rb'/(?:home|Users)/[^/\s"\\]+')


def clean(data, replacements=()):
    """Redact credentials and home paths; caller supplies private identity rules."""
    count = 0
    for pattern, replacement in [(TOKEN, b'REDACTED_CREDENTIAL'), (LOCAL, b'/home/reviewer')]:
        data, n = pattern.subn(replacement, data)
        count += n
    for source, replacement in replacements:
        count += data.count(source)
        data = data.replace(source, replacement)
    return data, count


def add(archive, name, data):
    item = tarfile.TarInfo(name)
    item.size = len(data)
    item.mode = 0o644
    archive.addfile(item, io.BytesIO(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--redactions', type=Path, help='Private JSON mapping of identity strings to replacements; never bundle this file.')
    args = parser.parse_args()
    replacements = [(a.encode(), b.encode()) for a,b in json.loads(args.redactions.read_text()).items()] if args.redactions else []
    source = args.source_root.resolve()
    frozen = json.loads((ROOT/'replication/results/paper_results.json').read_text())
    files = set()
    for attempt in frozen['attempts']:
        for item in attempt['sources']:
            p = source/item['path']
            if hashlib.sha256(p.read_bytes()).hexdigest() != item['sha256']:
                raise ValueError(f'frozen source mismatch: {item["path"]}')
        pred = source/next(s['path'] for s in attempt['sources'] if s['path'].endswith('prediction.json'))
        if hashlib.sha256((pred.parent/'model.patch').read_bytes()).hexdigest() != attempt['model_patch_sha256']:
            raise ValueError(f'model patch mismatch: {pred.relative_to(source)}')
    ids = [r['instance_id'] for r in frozen['tasks']]
    for run in frozen['runs']:
        p = source/run['evaluation_path']
        q = source/str(Path(run['source']['path']).parent)
        for directory in [p,q]:
            files.update(f for f in directory.iterdir() if f.is_file())
            for iid in ids:
                files.update(f for f in (directory/iid/'s0').rglob('*') if f.is_file() and '__pycache__' not in f.parts)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    manifest = {'attempts':len(frozen['attempts']), 'files':[],
                'redaction': 'Local home paths, project/owner identifiers and recognized access tokens. Original hashes are provenance; archive hashes verify extracted redacted files.',
                'manual_adjudications': [a for a in frozen['attempts'] if a['manual']]}
    with args.output.open('xb') as raw, gzip.GzipFile(fileobj=raw,mode='wb',mtime=0) as gz, tarfile.open(fileobj=gz,mode='w|') as archive:
        for p in sorted(files):
            if p.is_symlink() or p.name.startswith('.env'):
                raise ValueError(f'unsafe archive input: {p.relative_to(source)}')
            data = p.read_bytes()
            name = p.relative_to(source).as_posix()
            redacted, count = clean(data, replacements)
            if p.name == 'model.patch' and data != redacted:
                raise ValueError(f'model patch needs explicit review: {name}')
            add(archive,name,redacted)
            manifest['files'].append({'path':name,'source_sha256':hashlib.sha256(data).hexdigest(),
                                     'sha256':hashlib.sha256(redacted).hexdigest(),'bytes':len(redacted),'redactions':count})
        add(archive,'RUNS_MANIFEST.json',json.dumps(manifest,indent=2).encode()+b'\n')
    summary = {'archive':args.output.name, 'sha256':hashlib.file_digest(args.output.open('rb'),'sha256').hexdigest(),
               'bytes':args.output.stat().st_size,'attempts':len(frozen['attempts']),'files':len(files),
               'redacted_files':sum(f['redactions']>0 for f in manifest['files']),
               'manual_attempts':len(manifest['manual_adjudications'])}
    args.output.with_suffix('.manifest.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))

if __name__ == '__main__':
    main()
