"""Copy bundled FIPS inputs to the harness, preserving the existing lock exactly."""
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    dest = ROOT / 'harness/specs'
    documents = json.loads((dest / 'specs.lock.json').read_text())['documents']
    pairs = []
    for document in documents.values():
        for key, directory in [('pdf', 'pdf'), ('markdown', 'markdown')]:
            if key not in document:
                continue
            source = ROOT / 'replication/specs' / directory / document[key]
            expected = document[key + '_sha256']
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError(f'Source hash mismatch: {source}')
            target = dest / document[key]
            if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                raise ValueError(f'Refusing to overwrite different document: {target}')
            pairs.append((source, target))
    for source, target in pairs:
        shutil.copy2(source, target)
    print(f'Prepared {len(documents)} hash-verified FIPS documents and their Markdown files; lock unchanged.')


if __name__ == '__main__':
    main()
