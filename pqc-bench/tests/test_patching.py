from __future__ import annotations

import unittest

from pqc_bench.patching import build_patches
from pqc_bench.recipes import Recipe


def patch_for(path: str, old: str = "old", new: str = "new") -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -1 +1 @@\n"
        f"-{old}\n"
        f"+{new}\n"
    )


class GenericPatchOverrideTests(unittest.TestCase):
    def test_exact_file_override_moves_fix_file_to_test_patch(self) -> None:
        recipe = Recipe(
            base_image="golang:bookworm",
            system_packages=(),
            build_commands=(),
            test_command="go test ./...",
            test_patch_files=("templates/acvp.templ.go",),
        )
        row = {
            "patch": patch_for("templates/acvp.templ.go") + patch_for("pkg.go"),
            "test_patch": patch_for("pkg_test.go"),
        }

        fix, test = build_patches(row, recipe)

        self.assertNotIn("b/templates/acvp.templ.go", fix)
        self.assertIn("b/pkg.go", fix)
        self.assertIn("b/templates/acvp.templ.go", test)
        self.assertIn("b/pkg_test.go", test)

    def test_exact_file_override_rejects_missing_path(self) -> None:
        recipe = Recipe(
            base_image="golang:bookworm",
            system_packages=(),
            build_commands=(),
            test_command="go test ./...",
            test_patch_files=("templates/missing.templ.go",),
        )
        row = {"patch": patch_for("pkg.go"), "test_patch": ""}

        with self.assertRaisesRegex(ValueError, "exact, repo-relative"):
            build_patches(row, recipe)

    def test_promoted_instance_uses_frozen_patch_split(self) -> None:
        recipe = Recipe(
            base_image="golang:bookworm",
            system_packages=(),
            build_commands=(),
            test_command="go test ./...",
            test_patch_files=("templates/acvp.templ.go",),
        )
        row = {
            "patch": "frozen fix\n",
            "test_patch": "frozen test\n",
            "pqc_bench": {"valid": True},
        }

        self.assertEqual(("frozen fix\n", "frozen test\n"), build_patches(row, recipe))


if __name__ == "__main__":
    unittest.main()
