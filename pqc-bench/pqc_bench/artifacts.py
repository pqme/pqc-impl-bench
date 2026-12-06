"""Versioned, reversible separation of JSONL metadata from large row payloads.

Compact indexes retain ordinary metadata fields. Each row points to a compressed,
SHA-256-addressed original JSONL record, so restore preserves even source spacing
and blank lines. Existing self-contained manifests remain supported unchanged.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

REFERENCE = "_pqc_bench_artifact"
VERSION = 1
LARGE_FIELDS = frozenset({"patch", "test_patch", "raw_patch", "rawPullFiles", "files"})


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _original_record(row: dict, manifest: Path) -> bytes:
    ref = row[REFERENCE]
    if not isinstance(ref, dict) or set(ref) != {
        "version",
        "path",
        "sha256",
        "bytes",
        "omitted_fields",
    }:
        raise ValueError("Invalid compact-manifest reference")
    if ref["version"] != VERSION or not re.fullmatch(
        r"[0-9a-f]{64}", str(ref["sha256"])
    ):
        raise ValueError("Unsupported artifact version or digest")
    if type(ref["bytes"]) is not int or ref["bytes"] < 1:
        raise ValueError("Invalid artifact byte length")
    omitted = ref["omitted_fields"]
    if not isinstance(omitted, list) or any(not isinstance(k, str) for k in omitted):
        raise ValueError("Invalid omitted fields")
    if len(omitted) != len(set(omitted)) or set(omitted) - LARGE_FIELDS:
        raise ValueError("Unsupported omitted fields")
    path = Path(ref["path"])
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Artifact paths must stay inside the manifest directory")
    path = (manifest.parent / path).resolve()
    if not path.is_relative_to(manifest.parent.resolve()):
        raise ValueError("Artifact symlink escapes the manifest directory")
    with gzip.open(path, "rb") as handle:
        raw = handle.read(ref["bytes"] + 1)
    if len(raw) != ref["bytes"] or _digest(raw) != ref["sha256"]:
        raise ValueError(f"Artifact checksum mismatch: {path}")
    original = json.loads(raw)
    if not isinstance(original, dict) or REFERENCE in original:
        raise ValueError("Artifact must contain one original, self-contained row")
    metadata = {k: v for k, v in original.items() if k not in omitted}
    if any(k not in original for k in omitted) or metadata != {
        k: v for k, v in row.items() if k != REFERENCE
    }:
        raise ValueError("Compact metadata differs from its original record")
    return raw


def resolve_row(row: dict, manifest: Path) -> dict:
    """Hydrate a compact row, checking its content and metadata before use."""
    return json.loads(_original_record(row, manifest)) if REFERENCE in row else row


def _store(raw: bytes, directory: Path) -> Path:
    digest = _digest(raw)
    path = directory / digest[:2] / f"{digest}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with gzip.open(path, "rb") as source:
            if source.read(len(raw) + 1) != raw:
                raise ValueError(f"Existing artifact is corrupt: {path}")
        return path
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=output, mtime=0
            ) as compressed:
                compressed.write(raw)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    temporary.replace(path)
    return path


def pack(source: Path, destination: Path) -> dict:
    """Create a new compact bundle; never replace the source or an existing index."""
    if source.resolve() == destination.resolve() or destination.exists():
        raise ValueError("Pack requires a new output path, separate from its source")
    provenance = destination.with_name(destination.name + ".provenance.json")
    if provenance.exists():
        raise ValueError(f"Provenance already exists: {provenance}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    store = destination.parent / (destination.stem + ".artifacts")
    source_hash = hashlib.sha256()
    index_hash = hashlib.sha256()
    seen = set()
    count = 0
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
        temporary = Path(output.name)
        try:

            def emit(raw: bytes) -> None:
                nonlocal count
                row = json.loads(raw)
                if not isinstance(row, dict) or REFERENCE in row:
                    raise ValueError(
                        "Pack requires original self-contained rows; restore compact inputs first"
                    )
                iid = row.get("instance_id")
                if not isinstance(iid, str) or not iid or iid in seen:
                    raise ValueError(f"Missing or duplicate instance_id: {iid}")
                seen.add(iid)
                omitted = sorted(LARGE_FIELDS & row.keys())
                path = _store(raw, store)
                metadata = {k: v for k, v in row.items() if k not in omitted}
                metadata[REFERENCE] = {
                    "version": VERSION,
                    "path": path.relative_to(destination.parent).as_posix(),
                    "sha256": _digest(raw),
                    "bytes": len(raw),
                    "omitted_fields": omitted,
                }
                line = (json.dumps(metadata, ensure_ascii=False) + "\n").encode("utf-8")
                output.write(line)
                index_hash.update(line)
                count += 1

            pending = bytearray()
            has_row = False
            with source.open("rb") as handle:
                for line in handle:
                    source_hash.update(line)
                    if line.strip() and has_row:
                        emit(bytes(pending))
                        pending.clear()
                    pending.extend(line)
                    has_row = has_row or bool(line.strip())
            if not has_row:
                raise ValueError("Cannot pack an empty manifest")
            emit(bytes(pending))
            output.flush()
            os.fsync(output.fileno())
            info = {
                "schema_version": VERSION,
                "rows": count,
                "source_sha256": source_hash.hexdigest(),
                "index_sha256": index_hash.hexdigest(),
                "source_name": source.name,
            }
            # The index is published last. An interrupted build cannot be read as
            # a completed bundle; already-written immutable blobs can be reused.
            with provenance.open("x", encoding="utf-8") as handle:
                json.dump(info, handle, indent=2)
                handle.write("\n")
            temporary.replace(destination)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    return info


def verify_or_restore(source: Path, destination: Path | None = None) -> dict:
    if destination is not None and (
        destination.exists() or destination.resolve() == source.resolve()
    ):
        raise ValueError("Restore requires a new output path")
    provenance = json.loads(
        source.with_name(source.name + ".provenance.json").read_text()
    )
    if provenance["schema_version"] != VERSION:
        raise ValueError("Unsupported provenance schema")
    restored_hash = hashlib.sha256()
    index_hash = hashlib.sha256()
    count = 0
    seen = set()
    output = None
    temporary = None
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        output = tempfile.NamedTemporaryFile(dir=destination.parent, delete=False)
        temporary = Path(output.name)
    try:
        with source.open("rb") as handle:
            for line in handle:
                index_hash.update(line)
                if not line.strip():
                    continue
                row = json.loads(line)
                iid = row["instance_id"]
                if iid in seen:
                    raise ValueError(f"Duplicate instance_id: {iid}")
                seen.add(iid)
                raw = _original_record(row, source)
                restored_hash.update(raw)
                if output:
                    output.write(raw)
                count += 1
        if (
            count != provenance["rows"]
            or index_hash.hexdigest() != provenance["index_sha256"]
            or restored_hash.hexdigest() != provenance["source_sha256"]
        ):
            raise ValueError("Bundle provenance mismatch")
        if output:
            output.flush()
            os.fsync(output.fileno())
            output.close()
            temporary.replace(destination)
    finally:
        if output:
            output.close()
        if temporary:
            temporary.unlink(missing_ok=True)
    return provenance


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("pack", "verify", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if (args.operation == "verify") != (args.out is None):
        parser.error("pack/restore require --out; verify does not accept --out")
    try:
        info = (
            pack(args.source, args.out)
            if args.operation == "pack"
            else verify_or_restore(args.source, args.out)
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(info, indent=2))
    return 0
