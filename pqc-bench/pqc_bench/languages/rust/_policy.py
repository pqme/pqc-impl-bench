"""The recipe overrides and the file shapes that bypass hunk peeling."""

from __future__ import annotations

def _is_cargo_manifest(path: str) -> bool:
    """Whether path is Cargo build metadata, which is fix-side by default."""
    return path.rsplit("/", 1)[-1] in ("Cargo.toml", "Cargo.lock")


def _validate_override_paths(
    test_patch_files: tuple[str, ...],
    fix_patch_files: tuple[str, ...],
    available_paths: set[str],
) -> None:
    """Reject stale/misspelled or conflicting exact-path recipe overrides."""
    for field, paths in (
        ("rust_test_patch_files", test_patch_files),
        ("rust_fix_patch_files", fix_patch_files),
    ):
        missing = sorted(set(paths) - available_paths)
        if missing:
            rendered = ", ".join(repr(path) for path in missing)
            raise ValueError(
                f"{field} path(s) not found in this PR's patch: {rendered}. "
                "Paths must be exact, repo-relative filenames."
            )
    both = sorted(set(test_patch_files) & set(fix_patch_files))
    if both:
        rendered = ", ".join(repr(path) for path in both)
        raise ValueError(
            "path(s) listed in both rust_test_patch_files and "
            f"rust_fix_patch_files: {rendered}. A path can be forced to only one side."
        )


def _is_atomic_file_change(header: str) -> bool:
    padded = f"\n{header}\n"
    return (
        "\n--- /dev/null\n" in padded          # newly created file
        or "\n+++ /dev/null\n" in padded        # deleted file
        or "\nrename from " in padded           # renamed file
    )
