"""Load NIST ACVP vector sets and verify they have not drifted.

A vector set is a directory holding the two files that matter:

    <algorithm>/prompt.json           the questions (seeds, messages, signatures)
    <algorithm>/expectedResults.json  the answers   (key bytes, or a verdict)

They are fetched from a *pinned commit* of usnistgov/ACVP-Server by
`fetch_acvp_vectors.py` and recorded in `manifest.json` with a SHA-256 per file.
This mirrors how the inference specs pin their source PDFs: a conformance score
is only meaningful if you can say exactly which vectors produced it, and a
silently-updated vector file would invalidate every stored report without
anyone noticing.

`load()` verifies digests by default. Pass verify=False only for local
experiments with hand-made vectors, never for a result you intend to keep.

Each vector set records **its own** commit. A single global commit was wrong:
fetching set B today would restamp set A, which was downloaded months earlier
and never re-fetched, so reports claimed a provenance that never existed. The
top-level `last_fetch_commit` is informational only — `commit_for()` is the
authority, and it refuses to guess.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from pqc_bench.paths import VECTORS_DIR
MANIFEST_NAME = "manifest.json"

PROMPT_FILE = "prompt.json"
EXPECTED_FILE = "expectedResults.json"
REQUIRED_FILES = (PROMPT_FILE, EXPECTED_FILE)


def sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class VectorSet:
    """One algorithm's questions and answers, already parsed."""

    algorithm: str
    directory: Path
    prompt: dict
    expected_results: dict

    @property
    def case_count(self) -> int:
        return sum(len(g.get("tests", [])) for g in self.prompt.get("testGroups", []))

    @property
    def parameter_sets(self) -> tuple[str, ...]:
        seen = {
            g.get("parameterSet")
            for g in self.prompt.get("testGroups", [])
            if g.get("parameterSet")
        }
        return tuple(sorted(seen))


def load_manifest(vectors_dir: Path = VECTORS_DIR) -> dict:
    path = vectors_dir / MANIFEST_NAME
    if not path.exists():
        raise SystemExit(
            f"ACVP vector manifest not found: {path}. "
            "Run `python3 fetch_acvp_vectors.py` first."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def commit_for(algorithm: str, vectors_dir: Path = VECTORS_DIR) -> str:
    """The commit *this* vector set was fetched from.

    Falls back to parsing the recorded tree URL for manifests written before
    per-set commits existed. Returns "" only when neither is available, so a
    report never inherits an unrelated set's commit.
    """
    entry = load_manifest(vectors_dir).get("vector_sets", {}).get(algorithm, {})
    commit = entry.get("commit")
    if commit:
        return commit
    url = entry.get("url", "")
    if "/tree/" in url:
        return url.split("/tree/", 1)[1].split("/", 1)[0]
    return ""


def available(vectors_dir: Path = VECTORS_DIR) -> tuple[str, ...]:
    """Algorithm names recorded in the manifest, sorted."""
    return tuple(sorted(load_manifest(vectors_dir).get("vector_sets", {})))


def verify(algorithm: str, vectors_dir: Path = VECTORS_DIR) -> None:
    """Raise if a vector file is missing or its digest differs from the manifest."""
    recorded = load_manifest(vectors_dir).get("vector_sets", {}).get(algorithm)
    if recorded is None:
        known = ", ".join(available(vectors_dir)) or "(none)"
        raise SystemExit(
            f"vector set {algorithm!r} is not in the manifest. Known: {known}"
        )
    # Fix: iterate the files we REQUIRE, not merely the ones the manifest
    # happens to list. Trusting the manifest's key set meant an omitted entry
    # silently skipped verification for that file - and a corrupted answer key
    # would have changed every score without complaint.
    digests = recorded.get("files", {})
    unhashed = [name for name in REQUIRED_FILES if name not in digests]
    if unhashed:
        raise SystemExit(
            f"manifest entry for {algorithm!r} has no digest for {unhashed}. "
            "Every required vector file must be hashed, or it would load "
            "unverified. Re-fetch with fetch_acvp_vectors.py."
        )

    directory = vectors_dir / algorithm
    for name, expected_digest in sorted(digests.items()):
        path = directory / name
        if not path.exists():
            raise SystemExit(f"vector file missing: {path}")
        actual = sha256_file(path)
        if actual != expected_digest:
            raise SystemExit(
                f"vector file changed since it was pinned: {path}\n"
                f"  manifest: {expected_digest}\n"
                f"  on disk:  {actual}\n"
                "Re-fetch with fetch_acvp_vectors.py, or restore the pinned file. "
                "Conformance results are not comparable across different vectors."
            )


def load(algorithm: str, vectors_dir: Path = VECTORS_DIR, verify_digests: bool = True) -> VectorSet:
    """Load one vector set, verifying its digests unless explicitly told not to."""
    if verify_digests:
        verify(algorithm, vectors_dir)
    directory = vectors_dir / algorithm
    if not directory.is_dir():
        raise SystemExit(f"vector set directory not found: {directory}")

    documents = {}
    for name in REQUIRED_FILES:
        path = directory / name
        if not path.exists():
            raise SystemExit(f"vector file missing: {path}")
        try:
            documents[name] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"vector file is not valid JSON: {path}: {exc}") from exc

    return VectorSet(
        algorithm=algorithm,
        directory=directory,
        prompt=documents[PROMPT_FILE],
        expected_results=documents[EXPECTED_FILE],
    )
