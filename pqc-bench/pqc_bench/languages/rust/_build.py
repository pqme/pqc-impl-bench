"""Assembling the fix and test patches from a PR's file diffs."""

from __future__ import annotations


from pqc_bench.diffs import (
    diff_header,
    file_path,
    is_test_path,
    merge_file_diffs,
    pure_rename_diff,
    split_file_diffs,
)
from ._hunks import split_rust_file
from ._policy import _is_cargo_manifest, _validate_override_paths


def _origin_is_test(diffs: list[str], fix_patch: str) -> bool:
    return not any(d.strip() and d in (fix_patch or "") for d in diffs)


def build_rust_patches(
    files: list[dict],
    test_patch_files: tuple[str, ...] = (),
    fix_patch_files: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Classify a Rust PR's *raw* per-file changes into (fix_patch, test_patch).

    `files` is the dataset row's `rawPullFiles` (or `files`): per-file dicts with
    `filename`, `patch` body, `status`, and optional `previous_filename`. This is
    the language-aware classifier driven from the raw source, mirroring
    scraper/patches/synthesize_patches_from_raw.ts — no pre-split patch is consumed, so
    nothing has to be merged and re-split. Every `.rs` file that isn't a
    test-by-location file is hunk-split (logic → fix, `#[cfg(test)]` + test-support
    derives → test); test-by-location and non-Rust files stay intact. Exact paths
    in `test_patch_files` are the deliberately narrow escape hatch for
    instance-specific test support such as a Cargo dev-dependency.

    Scope: it intentionally does not replicate the TS classifier's *inline-marker*
    detection for non-Rust files — those markers only matter for non-`.rs` files,
    which `cargo test` never runs, so their fix/test side cannot affect
    categorization, and the build is the soundness backstop regardless. Rust
    inline markers live in `.rs` files and are handled by `split_rust_file`.

    Callers must pass a *complete* file set (see `_raw_files_complete`): entries
    without a `patch` body are skipped, so an incomplete/truncated list would
    silently drop changes.
    """
    fix_out: list[str] = []
    test_out: list[str] = []
    forced_test = set(test_patch_files)
    forced_fix = set(fix_patch_files)
    available_paths = {f["filename"] for f in files if f.get("patch")}
    _validate_override_paths(test_patch_files, fix_patch_files, available_paths)
    for f in files:
        body = f.get("patch")
        path = f["filename"]
        status = f.get("status", "")
        prev = f.get("previous_filename")
        if not body:
            # A pure (100%-similarity) rename has no patch body — synthesize the
            # move so it is not silently dropped; route it by path like any other
            # file. Any other body-less entry is genuinely truncated → skip.
            if status == "renamed" and prev:
                diff = pure_rename_diff(path, prev)
            else:
                continue
        else:
            diff = diff_header(path, status, prev) + "\n" + body
        if path in forced_fix:
            # Keep the whole file fix-side, skipping co-located-test peeling.
            fix_out.append(diff.rstrip("\n"))
            continue
        if path in forced_test or is_test_path(path):
            test_out.append(diff.rstrip("\n"))
            continue
        if not path.endswith(".rs"):
            # Includes Cargo.toml/Cargo.lock: build metadata may itself be the
            # implementation fix, so it stays fix-side unless the recipe names
            # this exact path as instance-specific test support.
            fix_out.append(diff.rstrip("\n"))
            continue
        fix_d, test_d = split_rust_file(diff)
        if fix_d:
            fix_out.append(fix_d)
        if test_d:
            test_out.append(test_d)
    return "\n".join(fix_out), "\n".join(test_out)


def resplit_rust(
    fix_patch: str,
    test_patch: str,
    test_patch_files: tuple[str, ...] = (),
    fix_patch_files: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Re-split the union of a Rust PR's fix+test patches at hunk granularity.

    Fallback for rows that kept only the already-split patches (no usable raw
    files). Files appearing in both inputs are merged (their hunks pooled and
    re-sorted) before splitting, so a src file with a derive in `patch` and tests
    in `test_patch` is reasoned about as a whole. Cargo metadata follows the
    conservative fix-side policy (unless explicitly overridden); other non-Rust
    files pass through on the side they came in on.
    """
    union = "\n".join(p for p in (fix_patch, test_patch) if p and p.strip())
    by_path: dict[str, list[str]] = {}
    order: list[str] = []
    for fd in split_file_diffs(union):
        path = file_path(fd)
        if path not in by_path:
            by_path[path] = []
            order.append(path)
        by_path[path].append(fd)
    _validate_override_paths(test_patch_files, fix_patch_files, set(by_path))

    fix_out: list[str] = []
    test_out: list[str] = []
    forced_test = set(test_patch_files)
    forced_fix = set(fix_patch_files)
    for path in order:
        merged = merge_file_diffs(by_path[path])
        if path in forced_fix:
            # Keep the whole file fix-side, skipping co-located-test peeling.
            fix_out.append(merged)
            continue
        if path in forced_test or is_test_path(path):
            test_out.append(merged)
            continue
        if _is_cargo_manifest(path):
            # Override potentially stale pre-split input with the conservative
            # global policy. Recipes can force an exact manifest path above.
            fix_out.append(merged)
            continue
        if not path.endswith(".rs"):
            # Not Rust source, or a test-by-location file: leave intact on
            # whichever side it originated (don't hunk-split it).
            to_test = _origin_is_test(by_path[path], fix_patch)
            (test_out if to_test else fix_out).append(merged)
            continue
        fix_d, test_d = split_rust_file(merged)
        if fix_d:
            fix_out.append(fix_d)
        if test_d:
            test_out.append(test_d)

    return "\n".join(fix_out), "\n".join(test_out)
