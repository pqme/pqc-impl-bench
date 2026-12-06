"""Coverage for the NIST-standard implementation overnight suite."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


from pqc_bench.recipes import get_recipe
from pqc_bench.manifest import MANIFEST
from pqc_bench.diffs import file_path, split_file_diffs
from pqc_bench.manual_splits import reviewed_split
from pqc_bench.suite import (
    DEFAULT_JSONL,
    image_ready_for_suite,
    load_implementation_rows,
)

BENCH = Path(__file__).resolve().parents[1]


def _row(instance_id: str) -> dict:
    """The frozen manifest row for one instance."""
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["instance_id"] == instance_id:
            return row
    raise AssertionError(f"{instance_id} not in {MANIFEST}")

IMPLEMENTATIONS = {
    "RustCrypto__signatures-877": "RustCrypto/signatures",
    "Xor-el__CryptoLib4Pascal-115": "Xor-el/CryptoLib4Pascal",
    "cloudflare__circl-470": "cloudflare/circl",
    "cloudflare__circl-480": "cloudflare/circl",
    "cloudflare__circl-512": "cloudflare/circl",
    "openjdk__jdk-21478": "openjdk/jdk",
    "openjdk__jdk-21364": "openjdk/jdk",
    "orion-rs__orion-431": "orion-rs/orion",
    "orion-rs__orion-654": "orion-rs/orion",
    "openssl__openssl-26715-a": "openssl/openssl",
    "openssl__openssl-26715-b": "openssl/openssl",
    "open-quantum-safe__liboqs-1919": "open-quantum-safe/liboqs",
    "open-quantum-safe__liboqs-2175": "open-quantum-safe/liboqs",
    "randombit__botan-3893": "randombit/botan",
    "vlang__v-26711": "vlang/v",
}


class ImplementationSuiteRecipeTests(unittest.TestCase):
    def test_freeze_and_suite_share_nist_manifest(self) -> None:
        expected = BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl"
        self.assertEqual(expected, MANIFEST)
        self.assertEqual(expected, DEFAULT_JSONL)

    def test_every_implementation_has_distinct_broad_command(self) -> None:
        for instance_id, repo in IMPLEMENTATIONS.items():
            with self.subTest(instance_id=instance_id):
                recipe = get_recipe(repo, instance_id)
                self.assertTrue(recipe.full_test_command)
                self.assertNotEqual(recipe.test_command, recipe.full_test_command)







    def test_stale_reused_image_is_not_publishable(self) -> None:
        with self.subTest("patch verification failed before tests"):
            self.assertFalse(
                image_ready_for_suite(
                    Path("/does/not/exist"),
                    "stale Docker image: embedded fix.patch does not match",
                )
            )
        with self.subTest("verified image reached tests"):
            self.assertTrue(
                image_ready_for_suite(Path("/does/not/exist"), "[test] focused command: make")
            )

    def test_all_focused_and_broad_commands_are_valid_bash(self) -> None:
        for instance_id, repo in IMPLEMENTATIONS.items():
            recipe = get_recipe(repo, instance_id)
            for scope, command in (
                ("focused", recipe.test_command),
                ("broad", recipe.full_test_command or ""),
            ):
                with self.subTest(instance_id=instance_id, scope=scope):
                    proc = subprocess.run(
                        ["bash", "-n", "-c", command],
                        text=True,
                        capture_output=True,
                    )
                    self.assertEqual(0, proc.returncode, proc.stderr)


    def test_direct_manifest_implementation_set_matches_runner_scope(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        actual = {row["instance_id"] for row in load_implementation_rows(DEFAULT_JSONL)}
        self.assertEqual(set(IMPLEMENTATIONS), actual)

    def test_ml_dsa_877_frozen_split_does_not_leak_implementation(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        rows = (
            json.loads(line)
            for line in DEFAULT_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        row = next(
            row for row in rows
            if row["instance_id"] == "RustCrypto__signatures-877"
        )
        test_patch = row["test_patch"]
        fix_patch = row["patch"]

        self.assertIn("#[cfg(test)]", test_patch)
        for production_marker in (
            "mod algebra;",
            "pub struct MlDsa44;",
            "pub trait KeyGen:",
            "fn try_sign(",
        ):
            with self.subTest(production_marker=production_marker):
                self.assertNotIn(production_marker, test_patch)
                self.assertIn(production_marker, fix_patch)
        self.assertNotIn("#[cfg(test)]\nmod test", fix_patch)

    def test_new_circl_frozen_splits_keep_vectors_separate_from_code(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        wanted = {"cloudflare__circl-480", "cloudflare__circl-512"}
        rows = {}
        with DEFAULT_JSONL.open(encoding="utf-8") as manifest:
            for line in manifest:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row["instance_id"] in wanted:
                    rows[row["instance_id"]] = row
        self.assertEqual(wanted, set(rows))

        cases = (
            (
                "cloudflare__circl-480",
                "sign/mldsa/mldsa44/acvp_test.go",
                "sign/mldsa/testdata/ML-DSA-keyGen-FIPS204/prompt.json.gz",
                "sign/mldsa/mldsa44/dilithium.go",
            ),
            (
                "cloudflare__circl-512",
                "sign/slhdsa/acvp_test.go",
                "sign/slhdsa/testdata/keyGen_prompt.json.zip",
                "sign/slhdsa/slhdsa.go",
            ),
        )
        for instance_id, test_file, vector_file, production_file in cases:
            with self.subTest(instance_id=instance_id):
                test_patch = rows[instance_id]["test_patch"]
                fix_patch = rows[instance_id]["patch"]
                self.assertIn(test_file, test_patch)
                self.assertIn(vector_file, test_patch)
                self.assertNotIn(production_file, test_patch)
                self.assertIn(production_file, fix_patch)


    def test_orion_mlkem_frozen_split_keeps_vectors_separate_from_code(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        rows = (
            json.loads(line)
            for line in DEFAULT_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        row = next(row for row in rows if row["instance_id"] == "orion-rs__orion-431")
        test_patch = row["test_patch"]
        fix_patch = row["patch"]

        test_file = "tests/kem/mlkem/nist_keygen.rs"
        vector_file = (
            "tests/test_data/third_party/nist/ML-KEM/"
            "ml_kem_keygen_internalProjection.json"
        )
        implementation = "src/hazardous/kem/ml_kem/internal/mod.rs"
        self.assertIn(test_file, test_patch)
        self.assertIn(vector_file, test_patch)
        # Rust embeds unit tests in production paths. The reviewed split shares
        # those paths while keeping integration tests and vectors test-only.
        spec = reviewed_split(row)
        self.assertIsNotNone(spec)
        test_paths = {file_path(diff) for diff in split_file_diffs(test_patch)}
        fix_paths = {file_path(diff) for diff in split_file_diffs(fix_patch)}
        self.assertEqual(test_paths & fix_paths, set(spec["shared_paths"]))
        self.assertIn(implementation, test_paths & fix_paths)
        self.assertNotIn(test_file, fix_paths)
        self.assertNotIn(vector_file, fix_paths)




    def test_openjdk_ml_kem_frozen_split_keeps_vectors_separate_from_provider(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        rows = (
            json.loads(line)
            for line in DEFAULT_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        row = next(row for row in rows if row["instance_id"] == "openjdk__jdk-21478")
        test_patch = row["test_patch"]
        fix_patch = row["patch"]

        vector = (
            "test/jdk/sun/security/provider/acvp/data/"
            "ML-KEM-keyGen-FIPS203/internalProjection.json"
        )
        implementation = (
            "src/java.base/share/classes/com/sun/crypto/provider/ML_KEM.java"
        )
        self.assertIn(vector, test_patch)
        self.assertNotIn(implementation, test_patch)
        self.assertIn(implementation, fix_patch)
        self.assertNotIn(vector, fix_patch)

    def test_openjdk_ml_dsa_frozen_split_keeps_vectors_separate_from_provider(self) -> None:
        if not DEFAULT_JSONL.exists():
            self.skipTest(f"generated direct manifest is not present: {DEFAULT_JSONL}")
        rows = (
            json.loads(line)
            for line in DEFAULT_JSONL.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        row = next(row for row in rows if row["instance_id"] == "openjdk__jdk-21364")
        test_patch = row["test_patch"]
        fix_patch = row["patch"]

        vector = (
            "test/jdk/sun/security/provider/acvp/data/"
            "ML-DSA-keyGen-FIPS204/internalProjection.json"
        )
        implementation = (
            "src/java.base/share/classes/sun/security/provider/ML_DSA.java"
        )
        self.assertIn(vector, test_patch)
        self.assertNotIn(implementation, test_patch)
        self.assertIn(implementation, fix_patch)
        self.assertNotIn(vector, fix_patch)


if __name__ == "__main__":
    unittest.main()
