#!/usr/bin/env python3
"""Fetch NIST ACVP test vectors at a pinned commit and record their digests.

Vectors live in usnistgov/ACVP-Server, a ~1.2 GB repository. Only two small
files per algorithm are needed, so this downloads them individually rather than
cloning, and pins an exact commit so a conformance score always names the
vectors that produced it.

    python3 fetch_acvp_vectors.py --list
    python3 fetch_acvp_vectors.py ML-KEM-keyGen-FIPS203 ML-DSA-sigVer-FIPS204
    python3 fetch_acvp_vectors.py --all-pqc

Re-running is safe: existing vector sets keep their pinned commit unless
--commit says otherwise, and `manifest.json` is rewritten from what is on disk.

The repository declares no license in its GitHub metadata, so nothing is
vendored into version control by default — `acvp/vectors/` is fetched locally
and only `manifest.json` (URLs and digests) is meant to be committed.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from pqc_bench.acvp.vectors import (
    MANIFEST_NAME,
    REQUIRED_FILES,
    VECTORS_DIR,
    sha256_file,
)

REPO = "usnistgov/ACVP-Server"
VECTOR_ROOT = "gen-val/json-files"
DEFAULT_REF = "master"

# raw.githubusercontent.com serves file *content* only - it has no directory
# listing, so a path ending at a directory 404s. Fetches therefore use RAW_URL
# (always a file), while the manifest records TREE_URL, which a human can open.
RAW_URL = "https://raw.githubusercontent.com/{repo}/{commit}/{root}/{algorithm}/{name}"
TREE_URL = "https://github.com/{repo}/tree/{commit}/{root}/{algorithm}"
API_COMMIT = "https://api.github.com/repos/{repo}/commits/{ref}"
API_LISTING = "https://api.github.com/repos/{repo}/contents/{root}?ref={ref}"

# The post-quantum sets this project cares about. ACVP publishes many more
# (AES, SHA, ECDSA...); --all-pqc keeps the default scope to the three
# standardised PQC families.
# The -trN sets are ACVP technical revisions of the same mode, not replacements:
# ML-KEM-encapDecap-FIPS203-tr1 registers keyFormats ["seed", "expanded"] and
# supplies independently generated vectors. Both belong in --all-pqc, or
# "fetch everything" quietly means "fetch most of it".
PQC_VECTOR_SETS = (
    "ML-KEM-keyGen-FIPS203",
    "ML-KEM-encapDecap-FIPS203",
    "ML-KEM-encapDecap-FIPS203-tr1",
    "ML-DSA-keyGen-FIPS204",
    "ML-DSA-sigGen-FIPS204",
    "ML-DSA-sigGen-FIPS204-tr1",
    "ML-DSA-sigVer-FIPS204",
    "SLH-DSA-keyGen-FIPS205",
    "SLH-DSA-sigGen-FIPS205",
    "SLH-DSA-sigVer-FIPS205",
)

TIMEOUT_SECONDS = 180


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "pqc-bench-acvp"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def resolve_commit(ref: str) -> str:
    """Turn a branch name into the exact commit SHA it points at right now."""
    payload = json.loads(_get(API_COMMIT.format(repo=REPO, ref=ref)))
    return payload["sha"]


def list_remote_sets(ref: str = DEFAULT_REF) -> list[str]:
    payload = json.loads(_get(API_LISTING.format(repo=REPO, root=VECTOR_ROOT, ref=ref)))
    return sorted(entry["name"] for entry in payload if entry.get("type") == "dir")


def fetch_set(algorithm: str, commit: str, vectors_dir: Path) -> dict:
    """Download one vector set's files; return its manifest entry."""
    directory = vectors_dir / algorithm
    directory.mkdir(parents=True, exist_ok=True)

    files = {}
    for name in REQUIRED_FILES:
        url = RAW_URL.format(
            repo=REPO, commit=commit, root=VECTOR_ROOT, algorithm=algorithm, name=name
        )
        print(f"  {algorithm}/{name} ... ", end="", flush=True)
        try:
            payload = _get(url)
        except urllib.error.HTTPError as exc:
            raise SystemExit(
                f"\ncannot fetch {url}: HTTP {exc.code}. "
                f"Check the vector-set name with --list."
            ) from exc
        path = directory / name
        path.write_bytes(payload)
        files[name] = sha256_file(path)
        print(f"{len(payload):,} bytes")

    return {
        # Per-set, because sets are fetched at different times. A single global
        # commit would restamp sets that were never re-downloaded.
        "commit": commit,
        "url": TREE_URL.format(
            repo=REPO, commit=commit, root=VECTOR_ROOT, algorithm=algorithm
        ),
        "files": files,
    }


def load_existing(vectors_dir: Path) -> dict:
    path = vectors_dir / MANIFEST_NAME
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"source": f"https://github.com/{REPO}", "vector_sets": {}}


def write_manifest(manifest: dict, vectors_dir: Path) -> Path:
    manifest["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest["vector_sets"] = dict(sorted(manifest["vector_sets"].items()))
    path = vectors_dir / MANIFEST_NAME
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("algorithms", nargs="*",
                        help="Vector-set directory names, e.g. ML-KEM-keyGen-FIPS203.")
    parser.add_argument("--all-pqc", action="store_true",
                        help=f"Fetch all {len(PQC_VECTOR_SETS)} standardised PQC sets.")
    parser.add_argument("--list", action="store_true",
                        help="List vector sets available upstream and exit.")
    parser.add_argument("--commit", default=None,
                        help="Pin this exact commit instead of resolving --ref.")
    parser.add_argument("--ref", default=DEFAULT_REF,
                        help=f"Branch to resolve when --commit is absent (default: {DEFAULT_REF}).")
    parser.add_argument("--vectors-dir", type=Path, default=VECTORS_DIR,
                        help=f"Where to write vectors (default: {VECTORS_DIR}).")
    args = parser.parse_args()

    if args.list:
        for name in list_remote_sets(args.ref):
            print(name)
        return 0

    algorithms = list(PQC_VECTOR_SETS) if args.all_pqc else args.algorithms
    if not algorithms:
        parser.error("name at least one vector set, or pass --all-pqc / --list")

    commit = args.commit or resolve_commit(args.ref)
    print(f"[acvp] {REPO} @ {commit[:12]}")

    args.vectors_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_existing(args.vectors_dir)
    # Informational only: which commit the most recent fetch used. Each vector
    # set carries its own commit, because sets already on disk are not
    # re-downloaded and must keep the provenance they actually have.
    manifest.pop("commit", None)
    manifest["last_fetch_commit"] = commit
    for algorithm in algorithms:
        manifest["vector_sets"][algorithm] = fetch_set(algorithm, commit, args.vectors_dir)

    path = write_manifest(manifest, args.vectors_dir)
    print(f"[acvp] {len(algorithms)} vector set(s) pinned → {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
