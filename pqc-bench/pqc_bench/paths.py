"""Where things are, derived once.

Modules used to re-derive these with `Path(__file__).resolve().parents[N]`, which
bakes a file's own depth into its contents: move the file and the arithmetic is
silently wrong. Deriving them here means only this module knows how deep it sits.

`BENCH` is the pqc-bench directory; `ROOT` is the repository root, which the
benchmark export needs because it also reads what the collector produced.
"""

from __future__ import annotations

from pathlib import Path

BENCH = Path(__file__).resolve().parents[1]
ROOT = BENCH.parent

DOCKERFILE_TEMPLATE = BENCH / "Dockerfile.template"
RECIPES_DIR = BENCH / "recipes"
RESULTS_DIR = BENCH / "results"

# The ACVP asset tree. These names are recorded inside the evidence JSONs under
# acvp/findings/evidence/ and asserted by the test suite, so the directory cannot
# be renamed without invalidating published conformance results.
ACVP_DIR = BENCH / "acvp"
DRIVERS_DIR = ACVP_DIR / "drivers"
VECTORS_DIR = ACVP_DIR / "vectors"
DEPS_DIR = ACVP_DIR / "deps"
ACVP_RESULTS_DIR = RESULTS_DIR / "acvp"
