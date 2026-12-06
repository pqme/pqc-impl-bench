"""Offline third-party dependencies for ACVP drivers.

Containers run without a network, so a driver that needs crates the image does
not already cache has to find them locally. Such a driver commits a Cargo.lock
next to its Cargo.toml. `fetch_acvp_deps.py` downloads exactly the crates those
lockfiles pin, verifies each against the lockfile's SHA-256 checksum, and
unpacks them as a Cargo directory source under `acvp/deps/cargo`. The service
mounts `acvp/deps` read-only, next to the drivers.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import tarfile
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pqc_bench.acvp.drivers import DRIVERS_DIR

from pqc_bench.paths import DEPS_DIR
CARGO_VENDOR_DIR = DEPS_DIR / "cargo"
CRATES_IO_SOURCE = "registry+https://github.com/rust-lang/crates.io-index"
CRATE_URL = "https://static.crates.io/crates/{name}/{name}-{version}.crate"
CHECKSUM_FILE = ".cargo-checksum.json"


def _file_checksums(directory: Path) -> dict[str, str]:
    """SHA-256 every vendored crate file except Cargo's checksum marker."""
    checksums = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            raise ValueError(f"vendored dependency contains symlink: {relative}")
        if path.is_file() and relative != CHECKSUM_FILE:
            checksums[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return checksums


@dataclass(frozen=True, order=True)
class Crate:
    name: str
    version: str
    checksum: str

    @property
    def directory_name(self) -> str:
        return f"{self.name}-{self.version}"

    @property
    def url(self) -> str:
        return CRATE_URL.format(name=self.name, version=self.version)


def lockfiles(drivers_dir: Path = DRIVERS_DIR) -> list[Path]:
    """Every driver Cargo.lock whose crates must be available offline."""
    return sorted(drivers_dir.rglob("Cargo.lock"))


def locked_crates(lockfile: Path) -> list[Crate]:
    """The crates.io packages a lockfile pins. Path dependencies are skipped."""
    data = tomllib.loads(lockfile.read_text(encoding="utf-8"))
    crates = []
    for package in data.get("package", []):
        if package.get("source") != CRATES_IO_SOURCE:
            continue
        if "checksum" not in package:
            raise ValueError(f"{lockfile}: {package['name']} {package['version']} has no checksum")
        crates.append(Crate(package["name"], package["version"], package["checksum"]))
    return crates


def is_installed(crate: Crate, vendor_dir: Path = CARGO_VENDOR_DIR) -> bool:
    directory = vendor_dir / crate.directory_name
    marker = directory / CHECKSUM_FILE
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8"))
        files = recorded.get("files")
        return (
            recorded.get("package") == crate.checksum
            and isinstance(files, dict)
            and bool(files)
            and files == _file_checksums(directory)
        )
    except (OSError, json.JSONDecodeError, AttributeError, ValueError):
        return False


def install(crate: Crate, archive: bytes, vendor_dir: Path = CARGO_VENDOR_DIR) -> Path:
    """Verify a downloaded .crate archive and unpack it as a directory source."""
    digest = hashlib.sha256(archive).hexdigest()
    if digest != crate.checksum:
        raise ValueError(
            f"{crate.directory_name}: checksum {digest} does not match lockfile {crate.checksum}"
        )

    prefix = crate.directory_name + "/"
    vendor_dir.mkdir(parents=True, exist_ok=True)
    target = vendor_dir / crate.directory_name
    with tempfile.TemporaryDirectory(dir=vendor_dir) as scratch:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            members = tar.getmembers()
            for member in members:
                path = Path(member.name)
                if (
                    not member.name.startswith(prefix)
                    or path.is_absolute()
                    or ".." in path.parts
                    or not (member.isfile() or member.isdir())
                ):
                    raise ValueError(f"{crate.directory_name}: unexpected archive entry {member.name!r}")
            tar.extractall(scratch, members=members, filter="data")
        unpacked = Path(scratch) / crate.directory_name
        files = _file_checksums(unpacked)
        if not files:
            raise ValueError(f"{crate.directory_name}: archive contains no files")
        # Cargo verifies every directory-source file against this marker. We
        # also recheck it in is_installed(), so local changes cannot silently
        # survive between the verified download and an offline grading run.
        (unpacked / CHECKSUM_FILE).write_text(
            json.dumps({"files": files, "package": crate.checksum}, sort_keys=True),
            encoding="utf-8",
        )
        if target.exists():
            shutil.rmtree(target)
        unpacked.rename(target)
    return target
