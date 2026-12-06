"""Recursively audit release files, including compressed contents and archive metadata.

Use --identifiers with a private JSON list (or replacement-map keys), kept outside
this repository. No identifying values or credential contents are printed.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import tempfile
import tarfile
import zipfile
from pathlib import Path

TOKEN = re.compile(rb'(?:sk-or-v1-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|hf_[A-Za-z0-9]{34}\b)')


class Audit:
    def __init__(self, identifiers=(), *, max_depth=12, max_bytes=64 * 1024**3):
        self.identifiers = tuple(x.lower() for x in identifiers if x)
        self.max_depth, self.max_bytes = max_depth, max_bytes
        self.bytes = self.files = self.archives = 0
        self.issues = []

    def issue(self, name, kind):
        safe = name.encode()
        for value in self.identifiers:
            safe = re.sub(re.escape(value), b'[REDACTED]', safe, flags=re.I)
        item = {'path': TOKEN.sub(b'[REDACTED]', safe).decode(errors='replace'), 'kind': kind}
        if item not in self.issues:
            self.issues.append(item)

    def member_path(self, member, label):
        path = Path(member)
        if path.is_absolute() or ".." in path.parts:
            self.issue(label, "unsafe archive path")
        if (set(path.parts) & {".git", "__pycache__", ".pytest_cache", ".venv"}
                or path.suffix in {".pyc", ".pyo"}
                or path.name.startswith(".env") and path.name != ".env.example"):
            self.issue(label, "private or generated artifact")

    def inspect(self, data, name):
        lowered = data.lower()
        if any(x in lowered for x in self.identifiers):
            self.issue(name, 'identity')
        if TOKEN.search(data):
            self.issue(name, 'credential')

    def scan(self, stream, name, depth=0):
        if depth > self.max_depth:
            self.issue(name, 'archive depth limit'); return
        self.inspect(name.encode(), name)
        spooled = None
        try:
            prefix = stream.read(1024)
            self.inspect(prefix, name)
            is_gzip = prefix.startswith(b'\x1f\x8b')
            is_tar = prefix[257:262] == b'ustar' or name.endswith(('.tar', '.tar.gz', '.tgz', '.snapshot'))
            is_zip = prefix.startswith(b'PK\x03\x04') or name.endswith('.zip')
            if is_tar or is_gzip or is_zip:
                if depth:
                    # Nested streams may sit inside gzip; backward seeks would
                    # repeatedly decompress the entire outer archive.
                    spooled = tempfile.SpooledTemporaryFile(max_size=16 * 1024**2)
                    spooled.write(prefix)
                    shutil.copyfileobj(stream, spooled)
                    stream = spooled
                stream.seek(0)
            archive = None
            if is_tar or is_gzip:
                try:
                    archive = tarfile.open(fileobj=stream, mode='r|*')
                except tarfile.ReadError:
                    stream.seek(0)
                    if is_tar:
                        self.issue(name, 'unreadable tar archive'); return
            if archive is not None:
                self.archives += 1
                with archive:
                    for member in archive:
                        label = name + '!' + member.name
                        self.inspect(json.dumps({'name': member.name, 'owner': member.uname,
                            'group': member.gname, 'link': member.linkname,
                            'pax': member.pax_headers}, ensure_ascii=False).encode(), label)
                        self.member_path(member.name, label)
                        if member.isfile():
                            with archive.extractfile(member) as data:
                                self.scan(data, label, depth + 1)
                        elif not member.isdir():
                            self.issue(label, 'unsupported archive member')
                return
            if is_zip:
                self.archives += 1
                with zipfile.ZipFile(stream) as archive:
                    self.inspect(archive.comment, name)
                    for member in archive.infolist():
                        label = name + '!' + member.filename
                        self.inspect(member.filename.encode() + member.comment + member.extra, label)
                        self.member_path(member.filename, label)
                        if not member.is_dir():
                            with archive.open(member) as data:
                                self.scan(data, label, depth + 1)
                return
            if is_gzip:
                self.archives += 1
                with gzip.GzipFile(fileobj=stream, mode='rb') as data:
                    self.scan(data, name + '!uncompressed', depth + 1)
                return
            if name.endswith(('.gz', '.tgz', '.zip', '.xz', '.bz2', '.7z')):
                self.issue(name, 'unsupported or unreadable compressed file'); return
            self.files += 1
            if prefix.startswith(b'version https://git-lfs.github.com/spec/v1'):
                self.issue(name, 'unhydrated LFS pointer')
            self.bytes += len(prefix)
            if self.bytes > self.max_bytes:
                self.issue(name, 'expanded byte limit'); return
            overlap = max([1024] + [len(x) for x in self.identifiers])
            tail = prefix[-overlap:]
            while chunk := stream.read(1024 * 1024):
                self.bytes += len(chunk)
                if self.bytes > self.max_bytes:
                    self.issue(name, 'expanded byte limit'); return
                self.inspect(tail + chunk, name)
                tail = (tail + chunk)[-overlap:]
        except (OSError, EOFError, ValueError, tarfile.TarError, zipfile.BadZipFile, RuntimeError):
            self.issue(name, 'unreadable content')
        finally:
            if spooled is not None:
                spooled.close()

    def report(self):
        return {'status': 'failed' if self.issues else 'passed', 'leaf_files_scanned': self.files,
                'archives_opened': self.archives, 'expanded_bytes_scanned': self.bytes,
                'issues': self.issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--identifiers', type=Path)
    args = parser.parse_args()
    identifiers = ()
    if args.identifiers:
        if args.identifiers.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            parser.error('keep private identity rules outside the source tree')
        rules = json.loads(args.identifiers.read_text())
        identifiers = [x.encode() for x in rules]
    audit = Audit(identifiers)
    for path in args.paths:
        with path.open('rb') as stream:
            audit.scan(stream, path.name)
    print(json.dumps(audit.report(), indent=2))
    return bool(audit.issues)


if __name__ == '__main__':
    raise SystemExit(main())
