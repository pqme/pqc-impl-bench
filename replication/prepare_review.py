"""Export and seal source files without Git history; preserve attribution and notices.

Optional identity substitutions come from a private JSON file outside the package.
Git history, credentials, caches, and local build outputs are never archive inputs.
"""
import argparse
import hashlib
import json
import re
import subprocess
import tarfile

try:
    from .audit_anonymity import Audit
except ImportError:
    from audit_anonymity import Audit
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIRS = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', '.venv', 'venv'}


def excluded(path):
    p = Path(path)
    return (bool(set(p.parts) & CACHE_DIRS) or p.suffix in {'.pyc', '.pyo'}
            or p.name.startswith('.env') and p.name != '.env.example')


def anonymize(raw, replacements=()):
    for source, replacement in replacements:
        raw = raw.replace(source, replacement)
    return raw


def seal(source, target, identifiers=()):
    """Archive only inventoried export files, even if checks created caches later."""
    record = json.loads((source/'ANONYMIZATION.json').read_text())
    paths = dict(record['files'])
    paths['ANONYMIZATION.json'] = hashlib.sha256((source/'ANONYMIZATION.json').read_bytes()).hexdigest()
    audit = Audit(identifiers)
    for name, digest in paths.items():
        p = Path(name)
        if p.is_absolute() or '..' in p.parts or excluded(p):
            raise ValueError(f'unsafe archive path: {name}')
        actual = source/p
        if actual.is_symlink() or not actual.resolve().is_relative_to(source.resolve()) or not actual.is_file():
            raise ValueError(f'unsafe archive input: {name}')
        with actual.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'export changed after inventory: {name}')
            stream.seek(0)
            audit.scan(stream, name)
    if audit.issues:
        raise ValueError('recursive anonymity audit failed: ' + json.dumps(audit.report()))
    target.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(target, 'w:gz') as archive:
        for name in sorted(paths):
            p = source/name
            info = tarfile.TarInfo('pqcimpl-bench/'+name)
            info.size = p.stat().st_size
            info.mode = 0o755 if p.stat().st_mode & 0o111 else 0o644
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ''
            with p.open('rb') as stream:
                archive.addfile(info, stream)
    return len(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--redactions', type=Path, help='Private JSON identity replacements; keep outside the source tree.')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--seal', action='store_true', help='Seal an existing validated export without regenerating it.')
    args = parser.parse_args()
    out = args.output.resolve()
    replacements = []
    if args.redactions:
        if args.redactions.resolve().is_relative_to(ROOT):
            parser.error('private redactions must be outside the source tree')
        replacements = [(a.encode(), b.encode()) for a,b in json.loads(args.redactions.read_text()).items()]
    if args.seal:
        if not args.archive:
            parser.error('--seal requires --archive')
        print(f'Archived {seal(out, args.archive, [a for a,b in replacements])} inventoried files.')
        return
    out.mkdir(parents=True, exist_ok=False)
    paths = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode().split('\0')
    changed = {}; originals = {}
    for name in sorted(set(paths)):
        if not name or excluded(name):
            continue
        p = ROOT/name
        if p.is_symlink():
            raise ValueError(f'unsafe source input: {name}')
        if not p.is_file():
            continue
        raw = p.read_bytes(); originals[name] = hashlib.sha256(raw).hexdigest()
        if raw.startswith(b'version https://git-lfs.github.com/spec/v1'):
            raise ValueError(f'unhydrated LFS input: {name}')
        legal = 'third_party/' in name or p.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE'))
        try:
            raw.decode('utf-8'); text = True
        except UnicodeDecodeError:
            text = False
        revised = anonymize(raw, replacements) if text and not legal else raw
        if name.endswith('.jsonl') and 'instances' in name and revised != raw:
            old = [json.loads(l) for l in raw.splitlines() if l.strip()]
            new = [json.loads(l) for l in revised.splitlines() if l.strip()]
            for a,b in zip(old,new,strict=True):
                for key in ['patch', 'test_patch', 'acvp_patch']:
                    if a.get(key) != b.get(key):
                        raise ValueError(f'patch anonymization is unsafe: {name}/{key}')
        if name == 'vector-rag/pyproject.toml':
            revised = re.sub(rb'authors = \[.*?\]\n', b'', revised, flags=re.S)
        dst = out/name; dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(revised); dst.chmod(p.stat().st_mode & 0o777)
        if raw != revised:
            changed[originals[name]] = hashlib.sha256(revised).hexdigest()
    checksum_files = [p for p in out.rglob('*.json') if 'checksum' in p.name or p.name.endswith('.lock.json')]
    for _ in range(8):
        any_change = False
        for p in checksum_files:
            raw = p.read_bytes(); new = raw
            for old,digest in changed.items():
                new = new.replace(old.encode(), digest.encode())
            if new != raw:
                changed[hashlib.sha256(raw).hexdigest()] = hashlib.sha256(new).hexdigest()
                p.write_bytes(new); any_change = True
        if not any_change:
            break
    lock_path = out/'replication/artifacts.lock.json'
    lock = json.loads(lock_path.read_text())
    rows = [json.loads(l) for l in (out/'pqc-bench/instances.jsonl').read_bytes().splitlines()]
    lock['dataset_sha256'] = hashlib.sha256((out/'pqc-bench/instances.jsonl').read_bytes()).hexdigest()
    lock['source_revision'] = 'replication-package-export'
    lock['images'] = {r['instance_id']:r['pqc_bench']['execution']['base_image'] for r in rows}
    for name in lock['files']:
        lock['files'][name] = hashlib.sha256((out/name).read_bytes()).hexdigest()
    lock_path.write_text(json.dumps(lock, indent=2)+'\n')
    report = {'source_files':len(originals), 'changes':[], 'files':{},
              'repository_url':'https://github.com/pqme/pqc-impl-bench',
              'paper_url':'https://arxiv.org/abs/2612.03088v1',
              'image_distribution':'Build locally with replication/build_images.py and activate pqc-bench/.local-images/env.sh.',
              'notice':'Git history and local caches omitted. Upstream patches and licensing notices preserved.'}
    for name, original in originals.items():
        digest = hashlib.sha256((out/name).read_bytes()).hexdigest()
        report['files'][name] = digest
        if digest != original:
            report['changes'].append({'path':name, 'original_sha256':original, 'sha256':digest})
    (out/'ANONYMIZATION.json').write_text(json.dumps(report, indent=2)+'\n')
    if args.archive:
        seal(out, args.archive, [a for a,b in replacements])
    print(f'Exported {len(originals)} files; {len(report["changes"])} changed for review.')


if __name__ == '__main__':
    main()
