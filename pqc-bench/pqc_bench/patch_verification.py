"""Verify that a benchmark's split patches reconstruct its original PR tree."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


_COMMIT_RE = re.compile(r"[0-9a-fA-F]{7,64}")
_TARGET_FIELDS = ("origin_commit", "head_commit", "headRefOid", "mergeCommitOid")
_RECONSTRUCTION_TARGET = "patch_reconstruction.target_commit"


class PatchVerificationError(RuntimeError):
    """The reconstruction could not be completed."""


@dataclass(frozen=True)
class PatchVerificationResult:
    instance_id: str
    base_commit: str
    target_commit: str
    target_field: str
    reconstructed_tree: str
    expected_tree: str
    differences: str = ""

    @property
    def matches(self) -> bool:
        return self.reconstructed_tree == self.expected_tree


def select_target_commit(
    row: dict, override: str | None = None
) -> tuple[str, str]:
    """Select the commit whose tree the stored PR patch is expected to produce."""
    if override:
        return _validated_commit(override, "--target-commit"), "command line"
    reconstruction = row.get("patch_reconstruction")
    if isinstance(reconstruction, dict) and reconstruction.get("target_commit"):
        target = str(reconstruction["target_commit"])
        return _validated_commit(target, _RECONSTRUCTION_TARGET), _RECONSTRUCTION_TARGET
    for field in _TARGET_FIELDS:
        value = row.get(field)
        if value:
            return _validated_commit(str(value), field), field
    raise PatchVerificationError(
        "row has no PR target commit; expected "
        f"{_RECONSTRUCTION_TARGET} or one of " + ", ".join(_TARGET_FIELDS)
    )


def verify_patch_reconstruction(
    row: dict,
    *,
    repository: str | Path | None = None,
    target_commit: str | None = None,
) -> PatchVerificationResult:
    """Apply test+gold patches at base and compare the result with the PR tree.

    ``repository`` may be an existing local clone or a clone URL. The source is
    cloned into a temporary directory, so the supplied repository is never
    modified.
    """
    instance_id = str(row.get("instance_id") or "unknown")
    base_commit = _validated_commit(str(row.get("base_commit") or ""), "base_commit")
    target, target_field = select_target_commit(row, target_commit)
    source = str(repository) if repository is not None else _repository_url(row)

    with tempfile.TemporaryDirectory(prefix="pqc-patch-verify-") as temp:
        checkout = Path(temp) / "repo"
        _run(["git", "clone", "--quiet", "--no-checkout", source, str(checkout)])
        _ensure_commit(checkout, base_commit, row)
        _ensure_commit(checkout, target, row)
        _run(["git", "checkout", "--quiet", "--detach", base_commit], cwd=checkout)

        # Match the benchmark's R3 order: tests first, then the gold solution.
        _apply_patch(checkout, "test.patch", str(row.get("test_patch") or ""))
        _apply_patch(checkout, "gold.patch", str(row.get("patch") or ""))

        # Staging the reconstructed checkout makes `git write-tree` include new,
        # deleted, binary, executable, and symlink entries. A plain `git diff`
        # would miss untracked files added by a patch.
        _run(["git", "add", "--all"], cwd=checkout)
        actual_tree = _output(["git", "write-tree"], cwd=checkout)
        expected_tree = _output(
            ["git", "rev-parse", f"{target}^{{tree}}"], cwd=checkout
        )
        differences = ""
        if actual_tree != expected_tree:
            name_status = _output_allow_empty(
                ["git", "diff", "--cached", "--name-status", target, "--"],
                cwd=checkout,
            )
            stat = _output_allow_empty(
                ["git", "diff", "--cached", "--stat", target, "--"], cwd=checkout
            )
            differences = "\n".join(part for part in (name_status, stat) if part)

    return PatchVerificationResult(
        instance_id=instance_id,
        base_commit=base_commit,
        target_commit=target,
        target_field=target_field,
        reconstructed_tree=actual_tree,
        expected_tree=expected_tree,
        differences=differences,
    )


def _validated_commit(value: str, label: str) -> str:
    if not _COMMIT_RE.fullmatch(value):
        raise PatchVerificationError(f"{label} is missing or is not a commit SHA: {value!r}")
    return value


def _repository_url(row: dict) -> str:
    for field in ("repoUrl", "baseRepositoryUrl"):
        value = row.get(field)
        if value:
            return str(value)
    repo = row.get("repo")
    if repo:
        return f"https://github.com/{repo}.git"
    raise PatchVerificationError("row has no repository URL or repo owner/name")


def _ensure_commit(checkout: Path, commit: str, row: dict) -> None:
    if _has_commit(checkout, commit):
        return

    attempts: list[tuple[str, str]] = [("origin", commit)]
    number = row.get("number")
    if number is not None:
        attempts.extend(
            [
                ("origin", f"refs/pull/{number}/head"),
                ("origin", f"refs/pull/{number}/merge"),
            ]
        )
    head_url = row.get("headRepositoryUrl")
    if head_url:
        attempts.append((str(head_url), commit))

    for remote, ref in attempts:
        subprocess.run(
            ["git", "fetch", "--quiet", "--no-tags", remote, ref],
            cwd=checkout,
            capture_output=True,
            text=True,
        )
        if _has_commit(checkout, commit):
            return
    raise PatchVerificationError(
        f"commit {commit} is unavailable from the repository and recorded PR refs"
    )


def _has_commit(checkout: Path, commit: str) -> bool:
    return subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=checkout,
        capture_output=True,
        text=True,
    ).returncode == 0


def _apply_patch(checkout: Path, name: str, patch: str) -> None:
    if not patch.strip():
        return
    patch_path = checkout.parent / name
    patch_path.write_text(
        patch if patch.endswith("\n") else patch + "\n", encoding="utf-8"
    )
    _run(
        [
            "git",
            "apply",
            "--index",
            "--whitespace=nowarn",
            "--ignore-whitespace",
            str(patch_path),
        ],
        cwd=checkout,
    )


def _run(command: list[str], cwd: Path | None = None) -> None:
    proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "command failed"
        raise PatchVerificationError(f"{' '.join(command[:2])} failed: {detail}")


def _output(command: list[str], cwd: Path) -> str:
    proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "command failed"
        raise PatchVerificationError(f"{' '.join(command[:2])} failed: {detail}")
    return proc.stdout.strip()


def _output_allow_empty(command: list[str], cwd: Path) -> str:
    proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        detail = proc.stderr.strip() or proc.stdout.strip() or "command failed"
        raise PatchVerificationError(f"{' '.join(command[:2])} failed: {detail}")
    return proc.stdout.strip()
