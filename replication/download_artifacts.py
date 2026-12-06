"""Restore release payloads without Git LFS; verify parts and assembled files."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
POINTER = b'version https://git-lfs.github.com/spec/v1\n'
CHUNK = 1024 * 1024


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def matches(path: Path, record: dict) -> bool:
    return path.is_file() and path.stat().st_size == record['bytes'] and digest(path) == record['sha256']


def safe_path(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if not name or str(relative) != name or relative == PurePosixPath('.') or relative.is_absolute() or '..' in relative.parts or '\\' in name:
        raise ValueError(f'unsafe artifact path: {name}')
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f'unsafe artifact path: {name}')
    return path


def load_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text())
    if manifest.get('schema_version') != 1 or not manifest.get('artifacts'):
        raise ValueError('unsupported or empty artifact manifest')
    ids, targets, names = set(), set(), set()
    for artifact in manifest['artifacts']:
        if artifact['id'] in ids or artifact['encoding'] not in {'gzip', 'identity'}:
            raise ValueError('duplicate artifact or unsupported encoding')
        ids.add(artifact['id'])
        if artifact['group'] not in {'dataset', 'snapshot', 'runs', 'search'}:
            raise ValueError('unsupported artifact group')
        if not artifact['targets'] or not artifact['parts']:
            raise ValueError('artifact needs targets and parts')
        if artifact['encoding'] == 'gzip' and len(artifact['parts']) != 1:
            raise ValueError('gzip artifacts require exactly one part')
        for target in artifact['targets']:
            safe_path(Path('/artifact-root'), target)
            if target in targets:
                raise ValueError('duplicate artifact destination')
            targets.add(target)
        for entry in [artifact, *artifact['parts']]:
            if type(entry['bytes']) is not int or entry['bytes'] < 1 or not re.fullmatch('[a-f0-9]{64}', entry['sha256']):
                raise ValueError('invalid artifact size or SHA-256')
        if artifact['encoding'] == 'identity' and sum(p['bytes'] for p in artifact['parts']) != artifact['bytes']:
            raise ValueError('part sizes differ from assembled size')
        for part in artifact['parts']:
            if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*', part['name']) or part['name'] in names:
                raise ValueError('unsafe or duplicate release asset name')
            if part['bytes'] >= 2 * 1024**3:
                raise ValueError('release assets must be smaller than 2 GiB')
            names.add(part['name'])
    return manifest


def fetch(base_url: str, part: dict, cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    target = safe_path(cache, part['name'])
    if matches(target, part):
        return target
    url = base_url.rstrip('/') + '/' + urllib.parse.quote(part['name'])
    if urllib.parse.urlsplit(url).scheme not in {'http', 'https', 'file'}:
        raise ValueError('use an HTTP(S) release URL or a file:// directory for local checks')
    temporary = None
    try:
        request = urllib.request.Request(url, headers={'User-Agent': 'PQCImpl-Bench-artifact-downloader', 'Accept-Encoding': 'identity'})
        with urllib.request.urlopen(request, timeout=60) as response, tempfile.NamedTemporaryFile(dir=cache, delete=False) as output:
            temporary = Path(output.name)
            sha, size = hashlib.sha256(), 0
            while block := response.read(CHUNK):
                size += len(block)
                if size > part['bytes']:
                    raise ValueError(f'oversized download: {part["name"]}')
                output.write(block)
                sha.update(block)
        if size != part['bytes'] or sha.hexdigest() != part['sha256']:
            raise ValueError(f'incomplete or corrupt download: {part["name"]}')
        temporary.replace(target)
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def restore(artifact: dict, root: Path, base_url: str, cache: Path, force: bool = False) -> None:
    destinations = [safe_path(root, name) for name in artifact['targets']]
    pending = []
    for path in destinations:
        if matches(path, artifact):
            continue
        if path.exists() and not force:
            with path.open('rb') as stream:
                if not stream.read(len(POINTER)).startswith(POINTER):
                    raise ValueError(f'refusing to overwrite changed file: {path}; inspect it or use --force')
        pending.append(path)
    if not pending:
        print(f'{artifact["id"]}: already verified', flush=True)
        return
    # Verify every part before touching any destination.
    parts = [fetch(base_url, part, cache) for part in artifact['parts']]
    pending[0].parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=pending[0].parent, delete=False) as output:
            temporary = Path(output.name)
            sha, size = hashlib.sha256(), 0
            for part in parts:
                opener = gzip.open if artifact['encoding'] == 'gzip' else open
                with opener(part, 'rb') as stream:
                    while block := stream.read(CHUNK):
                        size += len(block)
                        if size > artifact['bytes']:
                            raise ValueError(f'oversized assembled artifact: {artifact["id"]}')
                        sha.update(block)
                        output.write(block)
        if size != artifact['bytes'] or sha.hexdigest() != artifact['sha256']:
            raise ValueError(f'assembled checksum mismatch: {artifact["id"]}')
        # Stage aliases before installing them, preserving the exact same bytes.
        for destination in pending[1:]:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                alias = Path(output.name)
            try:
                shutil.copyfile(temporary, alias)
                alias.chmod(0o644)
                alias.replace(destination)
            finally:
                alias.unlink(missing_ok=True)
        temporary.chmod(0o644)
        temporary.replace(pending[0])
        print(f'{artifact["id"]}: restored and verified ({size:,} bytes)', flush=True)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument('--repo', help='GitHub owner/repository containing a published release')
    origin.add_argument('--base-url', help='Release asset directory URL (file:// supported for local verification)')
    parser.add_argument('--tag', help='Exact release tag; required with --repo')
    parser.add_argument('--manifest', type=Path, default=ROOT/'replication/downloads.json')
    parser.add_argument('--root', type=Path, default=ROOT, help='Restore files under this package root')
    parser.add_argument('--cache-dir', type=Path, help='Keep verified asset downloads here for reuse')
    parser.add_argument('--groups', nargs='+', default=['dataset', 'snapshot'], choices=['dataset', 'snapshot', 'runs', 'search'])
    parser.add_argument('--all', action='store_true', help='Also restore run and search archives')
    parser.add_argument('--force', action='store_true', help='Replace nonmatching local destination files')
    args = parser.parse_args()
    if args.repo:
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', args.repo) or not args.tag:
            parser.error('--repo needs owner/repository and --tag')
        base = f'https://github.com/{args.repo}/releases/download/{urllib.parse.quote(args.tag, safe="")}'
    else:
        base = args.base_url
    try:
        manifest = load_manifest(args.manifest)
        cache = args.cache_dir or args.root/'replication/.downloads'
        for artifact in manifest['artifacts']:
            if args.all or artifact['group'] in args.groups:
                restore(artifact, args.root, base, cache, args.force)
    except (ValueError, OSError, EOFError, urllib.error.URLError) as exc:
        print(f'Artifact download failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
