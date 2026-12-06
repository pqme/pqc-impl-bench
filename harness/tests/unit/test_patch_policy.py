"""Test-file policy applied to model patches before grading."""

from __future__ import annotations

import pytest

from pqcbench.grading.patch_policy import (
    apply_test_file_policy,
    created_paths,
    protected_test_paths,
    touched_paths,
)

IMPL = "diff --git a/kem/mlkem/kem.go b/kem/mlkem/kem.go\nindex 1..2 100644\n--- a/kem/mlkem/kem.go\n+++ b/kem/mlkem/kem.go\n@@ -1 +1 @@\n-a\n+b\n"
NEW_TEST = "diff --git a/kem/mlkem/mine_test.go b/kem/mlkem/mine_test.go\nnew file mode 100644\nindex 0000000..3\n--- /dev/null\n+++ b/kem/mlkem/mine_test.go\n@@ -0,0 +1 @@\n+t\n"
EDIT_TEST = "diff --git a/kem/mlkem/kem_test.go b/kem/mlkem/kem_test.go\nindex 4..5 100644\n--- a/kem/mlkem/kem_test.go\n+++ b/kem/mlkem/kem_test.go\n@@ -1 +1 @@\n-x\n+y\n"
HIDDEN = "diff --git a/vectors/acvp.json b/vectors/acvp.json\nnew file mode 100644\nindex 0000000..6\n--- /dev/null\n+++ b/vectors/acvp.json\n@@ -0,0 +1 @@\n+{}\n"
MIXED = "diff --git a/src/lib.rs b/src/lib.rs\nindex 7..8 100644\n--- a/src/lib.rs\n+++ b/src/lib.rs\n@@ -1 +1 @@\n-mod tests {}\n+mod tests { fn t() {} }\n"


def test_policy_keeps_implementation_and_flags_test_edits() -> None:
    hidden = created_paths(HIDDEN.splitlines(keepends=True))
    assert hidden == {"vectors/acvp.json"}
    result = apply_test_file_policy(IMPL + NEW_TEST + EDIT_TEST + HIDDEN + MIXED, hidden)
    assert result.graded_patch == IMPL + NEW_TEST + MIXED
    assert result.new_tests_discarded == ("vectors/acvp.json",)  # collides with a hidden test
    assert result.new_tests_kept == ("kem/mlkem/mine_test.go",)  # the agent's own, kept
    assert result.existing_tests_modified == ("kem/mlkem/kem_test.go",)
    assert result.kept_paths == ("kem/mlkem/kem.go", "kem/mlkem/mine_test.go", "src/lib.rs")


def test_policy_on_empty_and_test_only_patches() -> None:
    assert apply_test_file_policy("", set()).graded_patch == ""
    assert apply_test_file_policy(NEW_TEST, set()).graded_patch == NEW_TEST
    assert apply_test_file_policy(EDIT_TEST, set()).graded_patch == ""


def test_shared_sources_of_a_reviewed_split_stay_editable(tmp_path) -> None:
    shared = MIXED.replace("index 7..8 100644", "new file mode 100644\nindex 0000000..8")
    (tmp_path / "test.diff").write_text(HIDDEN + EDIT_TEST + shared)
    (tmp_path / "gold.diff").write_text(IMPL + shared)
    paths = protected_test_paths(tmp_path / "test.diff", tmp_path / "gold.diff")
    assert paths == {"vectors/acvp.json", "kem/mlkem/kem_test.go"}
    assert apply_test_file_policy(IMPL + MIXED + EDIT_TEST, paths).graded_patch == IMPL + MIXED


@pytest.mark.data
def test_real_shared_paths_are_not_test_files() -> None:
    from pqcbench.grading.surface import DEFAULT_TEST_GLOBS, matches_any
    from pqcbench.paths import default_layout

    for iid in ("RustCrypto__signatures-877", "orion-rs__orion-431", "orion-rs__orion-654"):
        d = default_layout().instances_dir / iid
        test = touched_paths((d / "test_patch.diff").read_text().splitlines())
        gold = touched_paths((d / "patch.diff").read_text().splitlines())
        shared = test & gold
        assert shared and not any(matches_any(p, DEFAULT_TEST_GLOBS) for p in shared)
