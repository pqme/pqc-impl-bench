"""Unit tests for vector loading and integrity checking.

A conformance score is only meaningful next to the vectors that produced it,
so a changed or missing vector file must stop the run rather than quietly
change the answer key.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pqc_bench.acvp import vectors


def _write_set(root: Path, algorithm: str, prompt: dict, expected: dict) -> None:
    directory = root / algorithm
    directory.mkdir(parents=True, exist_ok=True)
    (directory / vectors.PROMPT_FILE).write_text(json.dumps(prompt), encoding="utf-8")
    (directory / vectors.EXPECTED_FILE).write_text(json.dumps(expected), encoding="utf-8")


def _write_manifest(root: Path, algorithm: str, commit: str = "0" * 40) -> None:
    directory = root / algorithm
    (root / vectors.MANIFEST_NAME).write_text(
        json.dumps({
            "last_fetch_commit": commit,
            "vector_sets": {
                algorithm: {
                    "commit": commit,
                    "url": f"https://github.com/x/y/tree/{commit}/z/{algorithm}",
                    "files": {
                        name: vectors.sha256_file(directory / name)
                        for name in vectors.REQUIRED_FILES
                    },
                }
            },
        }),
        encoding="utf-8",
    )


class VectorLoadingTests(unittest.TestCase):
    ALGORITHM = "ML-KEM-keyGen-FIPS203"
    PROMPT = {
        "testGroups": [
            {"tgId": 1, "parameterSet": "ML-KEM-512", "tests": [{"tcId": 1}, {"tcId": 2}]},
            {"tgId": 2, "parameterSet": "ML-KEM-768", "tests": [{"tcId": 1}]},
        ]
    }
    EXPECTED = {"testGroups": [{"tgId": 1, "tests": [{"tcId": 1, "ek": "AA"}]}]}

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write_set(self.root, self.ALGORITHM, self.PROMPT, self.EXPECTED)
        _write_manifest(self.root, self.ALGORITHM)
        self.addCleanup(self._tmp.cleanup)

    def test_loads_and_summarises(self) -> None:
        vector_set = vectors.load(self.ALGORITHM, self.root)
        self.assertEqual(vector_set.case_count, 3)
        self.assertEqual(vector_set.parameter_sets, ("ML-KEM-512", "ML-KEM-768"))

    def test_commit_is_reported_per_vector_set(self) -> None:
        self.assertEqual(vectors.commit_for(self.ALGORITHM, self.root), "0" * 40)

    def test_a_later_fetch_does_not_restamp_an_older_set(self) -> None:
        # The bug this replaces: one global commit meant fetching set B today
        # restamped set A, downloaded months earlier and never re-fetched, so
        # reports claimed a provenance that never existed.
        manifest = json.loads((self.root / vectors.MANIFEST_NAME).read_text())
        manifest["last_fetch_commit"] = "9" * 40          # a newer fetch
        (self.root / vectors.MANIFEST_NAME).write_text(json.dumps(manifest))
        self.assertEqual(vectors.commit_for(self.ALGORITHM, self.root), "0" * 40)

    def test_commit_falls_back_to_the_tree_url(self) -> None:
        # Manifests written before per-set commits existed still carry the
        # truth in their URL; it must be read rather than guessed at.
        manifest = json.loads((self.root / vectors.MANIFEST_NAME).read_text())
        del manifest["vector_sets"][self.ALGORITHM]["commit"]
        (self.root / vectors.MANIFEST_NAME).write_text(json.dumps(manifest))
        self.assertEqual(vectors.commit_for(self.ALGORITHM, self.root), "0" * 40)

    def test_unknown_set_gets_no_commit_rather_than_a_borrowed_one(self) -> None:
        self.assertEqual(vectors.commit_for("ML-DSA-keyGen-FIPS204", self.root), "")

    def test_a_file_without_a_recorded_digest_is_refused(self) -> None:
        # Iterating only the hashes the manifest happens to list meant an
        # omitted entry silently skipped verification for that file.
        manifest = json.loads((self.root / vectors.MANIFEST_NAME).read_text())
        del manifest["vector_sets"][self.ALGORITHM]["files"][vectors.EXPECTED_FILE]
        (self.root / vectors.MANIFEST_NAME).write_text(json.dumps(manifest))
        with self.assertRaises(SystemExit) as ctx:
            vectors.load(self.ALGORITHM, self.root)
        self.assertIn(vectors.EXPECTED_FILE, str(ctx.exception))

    def test_modified_vector_file_is_rejected(self) -> None:
        # The scenario this guards: someone re-fetches vectors from a newer
        # upstream commit, and previously stored scores silently stop meaning
        # the same thing.
        path = self.root / self.ALGORITHM / vectors.EXPECTED_FILE
        path.write_text(json.dumps({"testGroups": []}), encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            vectors.load(self.ALGORITHM, self.root)
        self.assertIn("changed since it was pinned", str(ctx.exception))

    def test_verification_can_be_skipped_explicitly(self) -> None:
        path = self.root / self.ALGORITHM / vectors.EXPECTED_FILE
        path.write_text(json.dumps({"testGroups": []}), encoding="utf-8")
        loaded = vectors.load(self.ALGORITHM, self.root, verify_digests=False)
        self.assertEqual(loaded.expected_results, {"testGroups": []})

    def test_missing_file_is_rejected(self) -> None:
        (self.root / self.ALGORITHM / vectors.PROMPT_FILE).unlink()
        with self.assertRaises(SystemExit) as ctx:
            vectors.load(self.ALGORITHM, self.root)
        self.assertIn("missing", str(ctx.exception))

    def test_unknown_algorithm_lists_what_is_available(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            vectors.load("ML-DSA-sigGen-FIPS204", self.root)
        self.assertIn(self.ALGORITHM, str(ctx.exception))

    def test_absent_manifest_points_at_the_fetcher(self) -> None:
        (self.root / vectors.MANIFEST_NAME).unlink()
        with self.assertRaises(SystemExit) as ctx:
            vectors.load(self.ALGORITHM, self.root)
        self.assertIn("fetch_acvp_vectors.py", str(ctx.exception))


class ShippedVectorTests(unittest.TestCase):
    def test_committed_manifest_matches_files_on_disk(self) -> None:
        if not (vectors.VECTORS_DIR / vectors.MANIFEST_NAME).exists():
            self.skipTest("vectors not fetched; run fetch_acvp_vectors.py")
        for algorithm in vectors.available():
            with self.subTest(algorithm=algorithm):
                vectors.verify(algorithm)


if __name__ == "__main__":
    unittest.main()


class ManifestUrlTests(unittest.TestCase):
    """The manifest's provenance URL must be one a human can actually open.

    raw.githubusercontent.com serves file content only and has no directory
    listing, so a raw URL ending at a vector-set directory 404s. Fetches use
    per-file raw URLs; the manifest records a github.com/tree URL instead.
    """

    def test_recorded_urls_are_browsable_tree_urls(self) -> None:
        if not (vectors.VECTORS_DIR / vectors.MANIFEST_NAME).exists():
            self.skipTest("vectors not fetched; run fetch_acvp_vectors.py")
        manifest = vectors.load_manifest()
        self.assertTrue(manifest["vector_sets"], "manifest records no vector sets")
        for algorithm, entry in manifest["vector_sets"].items():
            with self.subTest(algorithm=algorithm):
                url = entry["url"]
                self.assertNotIn(
                    "raw.githubusercontent.com", url,
                    "a raw URL ending at a directory returns 404; record a tree URL",
                )
                self.assertIn("/tree/", url)
                self.assertTrue(url.endswith(algorithm))
                # Pinned to a commit, never to a moving branch name.
                self.assertIn(entry["commit"], url)


class FetcherCoverageTests(unittest.TestCase):
    """`--all-pqc` must actually mean all PQC sets.

    The -trN technical revisions were absent from PQC_VECTOR_SETS, so "fetch
    everything" quietly fetched most of it — and the missing
    ML-KEM-encapDecap-FIPS203-tr1 is the only set covering seed-format
    decapsulation keys.
    """

    def test_all_pqc_includes_the_technical_revisions(self) -> None:
        from pqc_bench.acvp import fetch_vectors as fetch_acvp_vectors

        for name in ("ML-KEM-encapDecap-FIPS203-tr1", "ML-DSA-sigGen-FIPS204-tr1"):
            self.assertIn(name, fetch_acvp_vectors.PQC_VECTOR_SETS)

    def test_all_pqc_covers_every_standardised_family_and_mode(self) -> None:
        from pqc_bench.acvp import fetch_vectors as fetch_acvp_vectors

        families = {name.split("-keyGen")[0].split("-sigGen")[0].split("-sigVer")[0]
                    .split("-encapDecap")[0] for name in fetch_acvp_vectors.PQC_VECTOR_SETS}
        self.assertEqual(families, {"ML-KEM", "ML-DSA", "SLH-DSA"})
