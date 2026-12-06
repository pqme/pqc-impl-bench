"""Per-language patch-building adapters.

Each module here owns the *policy* a language needs to turn a PR row into
(fix_patch, test_patch) — e.g. Rust's co-located `#[cfg(test)]` hunk splitting.
They are registered in `pqc_bench.patching` and dispatched by `recipe.language`.
The generic diff mechanics they build on live in `pqc_bench.diffs`.

Test-output parsing is deliberately *not* here: it varies by test runner, not by
language (Python has both unittest and pytest), so it stays in `pqc_bench.parse`
keyed by `recipe.parser`.
"""
