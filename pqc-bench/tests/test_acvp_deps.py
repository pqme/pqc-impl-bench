"""Unit tests for vendoring ACVP driver dependencies."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from pqc_bench.acvp import deps


def crate_archive(name: str, version: str, files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for path, content in files.items():
            info = tarfile.TarInfo(f"{name}-{version}/{path}")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


LOCKFILE = """
version = 4

[[package]]
name = "driver"
version = "0.0.0"
dependencies = ["hex"]

[[package]]
name = "hex"
version = "0.4.3"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "{checksum}"

[[package]]
name = "local"
version = "0.1.0"
"""


class LockfileTests(unittest.TestCase):
    def test_only_crates_io_packages_are_vendored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "Cargo.lock"
            lock.write_text(LOCKFILE.format(checksum="ab" * 32), encoding="utf-8")
            self.assertEqual(
                [deps.Crate("hex", "0.4.3", "ab" * 32)], deps.locked_crates(lock)
            )

    def test_registry_package_without_checksum_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "Cargo.lock"
            lock.write_text(
                LOCKFILE.format(checksum="x").replace('checksum = "x"\n', ""),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "no checksum"):
                deps.locked_crates(lock)

    def test_crate_url_points_at_crates_io(self) -> None:
        self.assertEqual(
            "https://static.crates.io/crates/hex/hex-0.4.3.crate",
            deps.Crate("hex", "0.4.3", "").url,
        )


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vendor = Path(self.temp.name) / "cargo"
        self.archive = crate_archive("hex", "0.4.3", {"Cargo.toml": b"[package]\n"})
        self.crate = deps.Crate("hex", "0.4.3", hashlib.sha256(self.archive).hexdigest())

    def test_install_unpacks_and_writes_cargo_checksum(self) -> None:
        target = deps.install(self.crate, self.archive, self.vendor)
        self.assertEqual(b"[package]\n", (target / "Cargo.toml").read_bytes())
        marker = json.loads((target / deps.CHECKSUM_FILE).read_text(encoding="utf-8"))
        self.assertEqual(
            {
                "files": {
                    "Cargo.toml": hashlib.sha256(b"[package]\n").hexdigest()
                },
                "package": self.crate.checksum,
            },
            marker,
        )
        self.assertTrue(deps.is_installed(self.crate, self.vendor))

    def test_modified_vendored_file_is_not_installed(self) -> None:
        target = deps.install(self.crate, self.archive, self.vendor)
        (target / "Cargo.toml").write_bytes(b"modified\n")
        self.assertFalse(deps.is_installed(self.crate, self.vendor))

    def test_deleted_vendored_file_is_not_installed(self) -> None:
        target = deps.install(self.crate, self.archive, self.vendor)
        (target / "Cargo.toml").unlink()
        self.assertFalse(deps.is_installed(self.crate, self.vendor))

    def test_extra_vendored_file_is_not_installed(self) -> None:
        target = deps.install(self.crate, self.archive, self.vendor)
        (target / "unexpected.txt").write_text("extra", encoding="utf-8")
        self.assertFalse(deps.is_installed(self.crate, self.vendor))

    def test_legacy_empty_file_map_is_not_installed(self) -> None:
        target = deps.install(self.crate, self.archive, self.vendor)
        (target / deps.CHECKSUM_FILE).write_text(
            json.dumps({"files": {}, "package": self.crate.checksum}),
            encoding="utf-8",
        )
        self.assertFalse(deps.is_installed(self.crate, self.vendor))

    def test_checksum_mismatch_is_rejected_before_unpacking(self) -> None:
        tampered = deps.Crate("hex", "0.4.3", "00" * 32)
        with self.assertRaisesRegex(ValueError, "does not match lockfile"):
            deps.install(tampered, self.archive, self.vendor)
        self.assertFalse((self.vendor / "hex-0.4.3").exists())

    def test_archive_entries_outside_the_crate_directory_are_rejected(self) -> None:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            info = tarfile.TarInfo("hex-0.4.3/../escape.txt")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        archive = buffer.getvalue()
        crate = deps.Crate("hex", "0.4.3", hashlib.sha256(archive).hexdigest())
        with self.assertRaisesRegex(ValueError, "unexpected archive entry"):
            deps.install(crate, archive, self.vendor)

    def test_other_version_is_not_reported_installed(self) -> None:
        deps.install(self.crate, self.archive, self.vendor)
        self.assertFalse(deps.is_installed(deps.Crate("hex", "0.4.3", "11" * 32), self.vendor))


class ShippedLockfileTests(unittest.TestCase):
    def test_every_shipped_lockfile_pins_checksummed_crates(self) -> None:
        for lock in deps.lockfiles():
            with self.subTest(lockfile=str(lock.relative_to(deps.DRIVERS_DIR))):
                crates = deps.locked_crates(lock)
                self.assertTrue(crates)
                self.assertTrue(all(len(crate.checksum) == 64 for crate in crates))


if __name__ == "__main__":
    unittest.main()
