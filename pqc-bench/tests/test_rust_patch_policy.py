from __future__ import annotations

import unittest

from pqc_bench.languages.rust import build_rust_patches, resplit_rust
from pqc_bench.patching import build_patches
from pqc_bench.recipes import Recipe


def changed_file(path: str, old: str = "old", new: str = "new") -> dict:
    return {
        "filename": path,
        "status": "modified",
        "patch": f"@@ -1 +1 @@\n-{old}\n+{new}",
    }


class RustPatchPolicyTests(unittest.TestCase):
    def test_fallback_preserves_non_rust_files_on_both_original_sides(self) -> None:
        diff = (
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-old\n+new"
        )
        recipe = Recipe(
            base_image="rust:slim", system_packages=(), build_commands=(),
            test_command="cargo test", language="rust",
        )
        for fix, test in ((diff, ""), ("", diff)):
            with self.subTest(side="fix" if fix else "test"):
                self.assertEqual((fix, test), resplit_rust(fix, test))
                for provenance in (
                    {},
                    {"filesTruncated": True, "patchFilesMissing": 0,
                     "rawPullFiles": [changed_file("unrelated.rs")]},
                    {"filesTruncated": False, "patchFilesMissing": 1,
                     "rawPullFiles": [{"filename": "README.md", "status": "modified"}]},
                ):
                    with self.subTest(provenance=provenance):
                        row = dict(provenance, patch=fix, test_patch=test)
                        self.assertEqual((fix, test), build_patches(row, recipe))

    def test_cargo_metadata_stays_fix_side_by_default(self) -> None:
        fix, test = build_rust_patches([
            changed_file("Cargo.toml"),
            changed_file("src/lib.rs"),
        ])

        self.assertIn("b/Cargo.toml", fix)
        self.assertIn("b/src/lib.rs", fix)
        self.assertNotIn("b/Cargo.toml", test)

    def test_exact_instance_override_moves_only_named_file(self) -> None:
        fix, test = build_rust_patches(
            [
                changed_file("Cargo.toml"),
                changed_file("nested/Cargo.toml"),
                changed_file("src/lib.rs"),
            ],
            ("nested/Cargo.toml",),
        )

        self.assertIn("b/Cargo.toml", fix)
        self.assertIn("b/src/lib.rs", fix)
        self.assertNotIn("b/nested/Cargo.toml", fix)
        self.assertIn("b/nested/Cargo.toml", test)

    def test_fix_override_keeps_colocated_tests_fix_side(self) -> None:
        # A .rs change that is purely a `#[cfg(test)]` addition: the generic policy
        # peels it to the test side, but rust_fix_patch_files pins the whole file
        # to fix (the escape hatch for a mis-peeled production hunk in such a file).
        colocated = {
            "filename": "src/kx.rs",
            "status": "modified",
            "patch": (
                "@@ -20,0 +21,4 @@ end\n"
                "+#[cfg(test)]\n"
                "+mod tests {\n"
                "+    fn t() {}\n"
                "+}"
            ),
        }

        # Baseline: without the override the co-located test peels to test_patch.
        fix, test = build_rust_patches([dict(colocated)])
        self.assertNotIn("b/src/kx.rs", fix)
        self.assertIn("b/src/kx.rs", test)

        # With the override the whole file stays fix-side and nothing leaks to test.
        fix, test = build_rust_patches([dict(colocated)], (), ("src/kx.rs",))
        self.assertIn("b/src/kx.rs", fix)
        self.assertIn("mod tests", fix)
        self.assertEqual("", test)

    def test_fix_and_test_overrides_cannot_overlap(self) -> None:
        with self.assertRaisesRegex(ValueError, "both"):
            build_rust_patches(
                [changed_file("src/kx.rs")],
                ("src/kx.rs",),
                ("src/kx.rs",),
            )

    def test_raw_split_rejects_unmatched_instance_override(self) -> None:
        with self.assertRaisesRegex(ValueError, "exact, repo-relative"):
            build_rust_patches(
                [changed_file("nested/Cargo.toml")],
                ("Cargo.toml",),
            )

    def test_fallback_moves_unoverridden_manifest_back_to_fix(self) -> None:
        manifest = (
            "diff --git a/Cargo.toml b/Cargo.toml\n"
            "--- a/Cargo.toml\n"
            "+++ b/Cargo.toml\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )

        fix, test = resplit_rust("", manifest)

        self.assertIn("b/Cargo.toml", fix)
        self.assertEqual("", test)

    def test_fallback_rejects_unmatched_instance_override(self) -> None:
        manifest = (
            "diff --git a/nested/Cargo.toml b/nested/Cargo.toml\n"
            "--- a/nested/Cargo.toml\n"
            "+++ b/nested/Cargo.toml\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )

        with self.assertRaisesRegex(ValueError, "exact, repo-relative"):
            resplit_rust("", manifest, ("Cargo.toml",))

    def test_fallback_fix_override_keeps_colocated_tests_fix_side(self) -> None:
        # The resplit_rust fallback path (the one #364 hit): the same src file
        # arrives split across both inputs — a logic hunk in the fix patch and a
        # `#[cfg(test)]` hunk in the test patch. rust_fix_patch_files re-pools them
        # wholly onto the fix side instead of re-peeling the test hunk out.
        fix_in = (
            "diff --git a/src/kx.rs b/src/kx.rs\n"
            "--- a/src/kx.rs\n"
            "+++ b/src/kx.rs\n"
            "@@ -1,2 +1,2 @@\n"
            "-old_logic\n"
            "+new_logic\n"
            " ctx\n"
        )
        test_in = (
            "diff --git a/src/kx.rs b/src/kx.rs\n"
            "--- a/src/kx.rs\n"
            "+++ b/src/kx.rs\n"
            "@@ -20,0 +21,3 @@ end\n"
            "+#[cfg(test)]\n"
            "+mod tests {\n"
            "+}\n"
        )

        # Baseline: without the override the co-located test peels to test_patch.
        fix, test = resplit_rust(fix_in, test_in)
        self.assertIn("new_logic", fix)
        self.assertIn("mod tests", test)

        # With the override the whole file stays fix-side and nothing leaks to test.
        fix, test = resplit_rust(fix_in, test_in, (), ("src/kx.rs",))
        self.assertIn("new_logic", fix)
        self.assertIn("mod tests", fix)
        self.assertEqual("", test)

    def test_fix_override_wired_through_recipe(self) -> None:
        # End-to-end: a recipe that declares rust_fix_patch_files reaches
        # resplit_rust via build_patches (the fallback taken when a row carries only
        # the stored split, no raw files) and keeps the named file wholly fix-side.
        recipe = Recipe(
            base_image="rust:slim",
            system_packages=(),
            build_commands=(),
            test_command="cargo test",
            language="rust",
            rust_fix_patch_files=("src/kx.rs",),
        )
        row = {
            "patch": (
                "diff --git a/src/kx.rs b/src/kx.rs\n"
                "--- a/src/kx.rs\n"
                "+++ b/src/kx.rs\n"
                "@@ -1,2 +1,2 @@\n"
                "-old_logic\n"
                "+new_logic\n"
                " ctx\n"
            ),
            "test_patch": (
                "diff --git a/src/kx.rs b/src/kx.rs\n"
                "--- a/src/kx.rs\n"
                "+++ b/src/kx.rs\n"
                "@@ -20,0 +21,3 @@ end\n"
                "+#[cfg(test)]\n"
                "+mod tests {\n"
                "+}\n"
            ),
        }

        fix, test = build_patches(row, recipe)
        self.assertIn("new_logic", fix)
        self.assertIn("mod tests", fix)
        self.assertEqual("", test)

    def test_promoted_instance_uses_frozen_patch_split(self) -> None:
        recipe = Recipe(
            base_image="rust:slim",
            system_packages=(),
            build_commands=(),
            test_command="cargo test",
            language="rust",
            rust_test_patch_files=("Cargo.toml",),
        )
        row = {
            "patch": "frozen fix\n",
            "test_patch": "frozen test\n",
            "pqc_bench": {"valid": True},
            "filesTruncated": False,
            "patchFilesMissing": 0,
            "rawPullFiles": [changed_file("Cargo.toml")],
        }

        self.assertEqual(
            ("frozen fix\n", "frozen test\n"),
            build_patches(row, recipe),
        )

    def test_pure_rename_without_body_is_not_dropped(self) -> None:
        # A file the PR only renames carries no patch body; it must still appear
        # (git's content-free rename shape), routed by path (a test file -> test).
        fix, test = build_rust_patches([
            changed_file("src/lib.rs"),
            {
                "filename": "tests/wycheproof_sign.rs.todo",
                "status": "renamed",
                "previous_filename": "tests/wycheproof_sign.rs",
            },
        ])
        self.assertIn("rename to tests/wycheproof_sign.rs.todo", test)
        self.assertIn("similarity index 100%", test)
        self.assertNotIn("wycheproof", fix)

    def test_pure_rename_preserved_through_build_patches_entrypoint(self) -> None:
        # End-to-end guard (not just the helper): a clean raw snapshot whose only
        # body-less entry is a pure rename must NOT fall back to the stored split,
        # which may already have dropped the rename. Regression for the bypass via
        # _raw_files_complete().
        row = {
            "patch": (
                "diff --git a/src/lib.rs b/src/lib.rs\n"
                "--- a/src/lib.rs\n+++ b/src/lib.rs\n@@ -1 +1 @@\n-old\n+new"
            ),
            "test_patch": "",
            "filesTruncated": False,
            "patchFilesMissing": 0,
            "rawPullFiles": [
                {"filename": "src/lib.rs", "status": "modified",
                 "patch": "@@ -1 +1 @@\n-old\n+new"},
                {"filename": "tests/x.rs.todo", "status": "renamed",
                 "previous_filename": "tests/x.rs"},
            ],
        }
        recipe = Recipe(
            base_image="x", system_packages=(), build_commands=(),
            test_command="t", language="rust",
        )
        fix, test = build_patches(row, recipe)
        self.assertIn("rename to tests/x.rs.todo", fix + test)

    def test_truncated_body_less_file_still_falls_back(self) -> None:
        # A body-less entry that is NOT a pure rename means a genuinely truncated
        # snapshot -> must fall back (not silently drop the change).
        from pqc_bench.languages.rust import _raw_files_complete
        row = {"filesTruncated": False, "patchFilesMissing": 0,
               "rawPullFiles": [{"filename": "src/a.rs", "status": "modified"}]}
        self.assertFalse(_raw_files_complete(row, row["rawPullFiles"]))

if __name__ == "__main__":
    unittest.main()
