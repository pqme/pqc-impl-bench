"""Rust patch-building policy.

Rust keeps `#[cfg(test)] mod tests { … }` in the same source file as the
implementation. A file-level test classifier therefore mis-assigns whole files,
and the R2/R3 evaluation breaks. Empirically (RustCrypto/signatures#895) the
breakage is subtle: the new tests need a *production* change to even COMPILE —
a `#[derive(…, Debug)]` added to `Hint`/`Signature` so `assert_eq!` works. That
derive is "test-support": it is production code, but it belongs with the tests,
not the logic fix. If it lands in fix_patch, R2 (base + test_patch) fails to
compile, the whole test binary errors, and R2_FAIL_TO_R3_PASS collapses to 0.

So the correct split routes two things to test_patch:
  1. hunks inside `#[cfg(test)]` (real tests),
  2. test-support production hunks (trait derives the tests need to compile),
and keeps only the genuine logic change in fix_patch — peeling a derive out of a
hunk that *also* contains logic (intra-hunk split) when necessary.

This heuristic does not separate new source files: those remain atomic. The
published Rust tasks use reviewed manual overrides in `patch_splits/`, checked
by `pqc_bench.patching` before language classification. R2 may legitimately fail
to compile because the implementation is missing; this is NOT_RUN, not a reason
to move implementation code into the test patch.

The generic diff mechanics this builds on live in `pqc_bench.diffs`.
`scraper/lib/split_hunks.ts` is a hand-maintained port of this module used by the
dataset pipeline. This copy is authoritative, being the one validated end-to-end
in Docker; a change here needs a matching change there.

Split across this package:

  _hunks    peeling a mixed src file into implementation and test halves
  _policy   the recipe overrides and file shapes that bypass peeling
  _build    assembling the fix and test patches from a PR's file diffs
"""

from __future__ import annotations


from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pqc_bench.recipes import Recipe


def _is_pure_rename(f: dict) -> bool:
    """A file the PR only renames: no `patch` body, but a real (recoverable) change.

    `build_rust_patches` synthesizes the move for these, so — unlike a genuinely
    truncated entry — a body-less pure rename does NOT make the raw snapshot
    incomplete.
    """
    return not f.get("patch") and f.get("status") == "renamed" and bool(f.get("previous_filename"))


def _raw_files_complete(row: dict, raw_files: list | None) -> bool:
    """True only when the raw per-file changes are a complete, applyable set.

    `build_rust_patches` skips entries that have no `patch` body *and* are not pure
    renames, so trusting raw files when any are missing or the snapshot was
    truncated would silently drop PR changes. Completeness must be *affirmatively*
    established: the enrichment records `filesTruncated`/`patchFilesMissing`, and
    only a row that carries both flags with clean values — plus, for every entry,
    either a patch body or a synthesizable pure rename — is treated as
    authoritative. Absent flags mean unknown provenance (e.g. older rows written
    before the flags existed), which is not the same as "clean", so they trigger
    the fallback to `resplit_rust` on the stored (possibly diff-recovered)
    patches.
    """
    if not raw_files:
        return False
    truncated = row.get("filesTruncated")
    missing = row.get("patchFilesMissing")
    if truncated is None or missing is None:
        return False  # unknown provenance → don't trust the raw snapshot
    if truncated or missing:
        return False
    # A body-less pure rename is recoverable (build_rust_patches emits it), so it
    # does not count as a missing/incomplete entry.
    return all(f.get("patch") or _is_pure_rename(f) for f in raw_files)


def build_patches(row: dict, recipe: "Recipe") -> tuple[str, str]:
    """Adapter entry point: a Rust row → (fix_patch, test_patch).

    Prefers the raw per-file changes (classified straight from source); falls
    back to re-splitting the stored patches when the raw snapshot is incomplete.
    """
    raw_files = row.get("rawPullFiles") or row.get("files")
    test_patch_files = recipe.rust_test_patch_files
    fix_patch_files = recipe.rust_fix_patch_files
    if _raw_files_complete(row, raw_files):
        return build_rust_patches(raw_files, test_patch_files, fix_patch_files)
    return resplit_rust(
        row["patch"], row["test_patch"], test_patch_files, fix_patch_files
    )

# Re-exported: these were importable from the single module this package
# replaced, and tests and `pqc_bench.patching` still import them by name.
from ._build import build_rust_patches, resplit_rust  # noqa: E402,F401
from ._hunks import split_rust_file  # noqa: E402,F401
