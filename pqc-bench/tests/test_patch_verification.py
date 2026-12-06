from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pqc_bench.patch_verification import (
    PatchVerificationError,
    select_target_commit,
    verify_patch_reconstruction,
)


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


class PatchVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "source"
        self.repo.mkdir()
        git(self.repo, "init", "--quiet")
        git(self.repo, "config", "user.name", "Test User")
        git(self.repo, "config", "user.email", "test@example.invalid")
        (self.repo / "implementation.txt").write_text("before\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

        (self.repo / "implementation.txt").write_text("after\n", encoding="utf-8")
        (self.repo / "feature_test.txt").write_text("new test\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "pull request")
        self.target = git(self.repo, "rev-parse", "HEAD")
        self.gold = git(
            self.repo, "diff", "--binary", self.base, self.target, "--", "implementation.txt"
        )
        self.tests = git(
            self.repo, "diff", "--binary", self.base, self.target, "--", "feature_test.txt"
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def row(self) -> dict:
        return {
            "instance_id": "example__repo-1",
            "repo": "example/repo",
            "number": 1,
            "base_commit": self.base,
            "origin_commit": self.target,
            "patch": self.gold,
            "test_patch": self.tests,
        }

    def test_split_patches_reconstruct_target_tree(self) -> None:
        result = verify_patch_reconstruction(self.row(), repository=self.repo)

        self.assertTrue(result.matches)
        self.assertEqual(result.reconstructed_tree, result.expected_tree)
        self.assertEqual(result.target_field, "origin_commit")

    def test_missing_change_reports_tree_mismatch(self) -> None:
        row = self.row()
        row["test_patch"] = ""

        result = verify_patch_reconstruction(row, repository=self.repo)

        self.assertFalse(result.matches)
        self.assertIn("feature_test.txt", result.differences)

    def test_submodule_pointer_change_reconstructs_target_tree(self) -> None:
        path = "dependency"
        git(
            self.repo,
            "update-index",
            "--add",
            "--cacheinfo",
            f"160000,{self.base},{path}",
        )
        git(self.repo, "commit", "--quiet", "-m", "add gitlink")
        link_base = git(self.repo, "rev-parse", "HEAD")

        git(
            self.repo,
            "update-index",
            "--cacheinfo",
            f"160000,{self.target},{path}",
        )
        git(self.repo, "commit", "--quiet", "-m", "update gitlink")
        link_target = git(self.repo, "rev-parse", "HEAD")
        patch = git(
            self.repo,
            "diff",
            "--binary",
            link_base,
            link_target,
            "--",
            path,
        )
        row = {
            "instance_id": "example__repo-gitlink",
            "repo": "example/repo",
            "base_commit": link_base,
            "origin_commit": link_target,
            "patch": patch,
            "test_patch": "",
        }

        result = verify_patch_reconstruction(row, repository=self.repo)

        self.assertTrue(result.matches)
        self.assertEqual(result.reconstructed_tree, result.expected_tree)

    def test_target_override_takes_priority(self) -> None:
        commit, field = select_target_commit(self.row(), self.base)

        self.assertEqual(commit, self.base)
        self.assertEqual(field, "command line")

    def test_recorded_reconstruction_target_takes_priority_over_pr_head(self) -> None:
        row = self.row()
        row.pop("origin_commit")
        row["headRefOid"] = "a" * 40
        row["patch_reconstruction"] = {"target_commit": self.target}

        commit, field = select_target_commit(row)

        self.assertEqual(commit, self.target)
        self.assertEqual(field, "patch_reconstruction.target_commit")

    def test_missing_target_is_rejected(self) -> None:
        row = self.row()
        row.pop("origin_commit")

        with self.assertRaisesRegex(PatchVerificationError, "no PR target commit"):
            select_target_commit(row)

    def test_unknown_instance_uses_setup_error_exit_code(self) -> None:
        manifest = Path(self.temp.name) / "instances.jsonl"
        manifest.write_text('{"instance_id":"known"}\n', encoding="utf-8")
        cli = Path(__file__).resolve().parents[1] / "verify_patch_reconstruction.py"

        proc = subprocess.run(
            [
                sys.executable,
                str(cli),
                "--jsonl",
                str(manifest),
                "--instance-id",
                "missing",
            ],
            capture_output=True,
            text=True,
        )

        self.assertEqual(2, proc.returncode)
        self.assertIn("not found", proc.stderr)


if __name__ == "__main__":
    unittest.main()
