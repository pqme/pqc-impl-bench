"""Turn a PR row into (fix_patch, test_patch), dispatched by `recipe.language`.

Most languages keep tests in separate files, so the dataset's file-level split
is already correct and the default builder passes the stored patches through
untouched. Candidate rows for languages that co-locate tests with implementation
(Rust) register an adapter under `pqc_bench.languages` that re-derives the split.
Promoted benchmark rows always use their stored, validated split unchanged.

Note the two independent axes: *patch building* varies by language (here), while
*test-output parsing* varies by test runner and is selected separately via
`recipe.parser` in `pqc_bench.parse`.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING, Callable

from pqc_bench.diffs import file_path, merge_file_diffs, split_file_diffs
from pqc_bench.languages import rust

if TYPE_CHECKING:
    from pqc_bench.recipes import Recipe


def _default_build(row: dict, recipe: "Recipe") -> tuple[str, str]:
    """File-level split is already correct: use the stored patches as-is."""
    return _force_file_sides(
        row["patch"],
        row["test_patch"],
        recipe.test_patch_files,
        recipe.fix_patch_files,
    )


def _force_file_sides(
    fix_patch: str,
    test_patch: str,
    test_patch_files: tuple[str, ...] = (),
    fix_patch_files: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Move exact file diffs between fix/test patches for generic recipes."""
    if not test_patch_files and not fix_patch_files:
        return fix_patch, test_patch

    forced_test = set(test_patch_files)
    forced_fix = set(fix_patch_files)
    both = sorted(forced_test & forced_fix)
    if both:
        rendered = ", ".join(repr(path) for path in both)
        raise ValueError(
            f"path(s) listed in both test_patch_files and fix_patch_files: {rendered}"
        )

    fix_diffs = split_file_diffs(fix_patch)
    test_diffs = split_file_diffs(test_patch)
    available = {file_path(fd) for fd in fix_diffs + test_diffs}
    missing = sorted((forced_test | forced_fix) - available)
    if missing:
        rendered = ", ".join(repr(path) for path in missing)
        raise ValueError(
            f"patch override path(s) not found in this PR's patch: {rendered}. "
            "Paths must be exact, repo-relative filenames."
        )

    fix_out: OrderedDict[str, list[str]] = OrderedDict()
    test_out: OrderedDict[str, list[str]] = OrderedDict()

    def add(target: OrderedDict[str, list[str]], fd: str) -> None:
        path = file_path(fd)
        target.setdefault(path, []).append(fd)

    for fd in fix_diffs:
        path = file_path(fd)
        add(test_out if path in forced_test else fix_out, fd)
    for fd in test_diffs:
        path = file_path(fd)
        add(fix_out if path in forced_fix else test_out, fd)

    return _render_file_groups(fix_out), _render_file_groups(test_out)


def _render_file_groups(groups: OrderedDict[str, list[str]]) -> str:
    return "\n".join(merge_file_diffs(diffs) for diffs in groups.values())


_BUILDERS: dict[str, Callable[[dict, "Recipe"], tuple[str, str]]] = {
    "rust": rust.build_patches,
}


def build_patches(row: dict, recipe: "Recipe") -> tuple[str, str]:
    """Return (fix_patch, test_patch) for `row`, per `recipe.language`."""
    from pqc_bench.manual_splits import reviewed_split

    if reviewed_split(row) is not None:
        return row["patch"], row["test_patch"]
    benchmark = row.get("pqc_bench")
    # Published rows carry validation metadata instead of a valid
    # flag. Accept legacy valid=True rows; never freeze an explicit failure or
    # an incomplete candidate record merely because it has a pqc_bench block.
    validated_fields = {
        "counts", "categories",
        "parser", "language", "validated_at",
    }
    frozen = isinstance(benchmark, dict) and (
        benchmark.get("valid") is True
        or ("valid" not in benchmark and validated_fields <= benchmark.keys())
    )
    if frozen:
        # A promoted benchmark row already contains the exact split that passed
        # R1/R2/R3. Keep it immutable even though rawPullFiles are retained for
        # provenance and splitter development.
        return row["patch"], row["test_patch"]
    return _BUILDERS.get(recipe.language, _default_build)(row, recipe)
