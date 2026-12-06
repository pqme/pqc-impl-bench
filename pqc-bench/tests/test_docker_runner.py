"""Tests for Docker image/patch reproducibility guards."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pqc_bench.docker_runner import verify_image_patches


class VerifyImagePatchesTests(unittest.TestCase):
    def _workdir(self, root: str) -> Path:
        workdir = Path(root)
        (workdir / "test.patch").write_bytes(b"test patch\n")
        (workdir / "fix.patch").write_bytes(b"fix patch\n")
        return workdir

    def test_matching_embedded_patches_pass(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            workdir = self._workdir(root)
            stdout = "".join(
                f"{hashlib.sha256((workdir / name).read_bytes()).hexdigest()}  /tmp/{name}\n"
                for name in ("test.patch", "fix.patch")
            )
            result = subprocess.CompletedProcess([], 0, stdout, "")
            with patch("pqc_bench.docker_runner.subprocess.run", return_value=result):
                verify_image_patches(workdir, "example/image:v0")

    def test_stale_embedded_patch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            workdir = self._workdir(root)
            result = subprocess.CompletedProcess(
                [], 0,
                "0" * 64 + "  /tmp/test.patch\n"
                + "0" * 64 + "  /tmp/fix.patch\n",
                "",
            )
            with patch("pqc_bench.docker_runner.subprocess.run", return_value=result):
                with self.assertRaisesRegex(RuntimeError, "stale Docker image"):
                    verify_image_patches(workdir, "example/image:v0")


if __name__ == "__main__":
    unittest.main()
