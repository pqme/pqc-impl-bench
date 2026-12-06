"""Build/test recipes, loaded from TOML data files under recipes/.

A recipe captures everything specific to *how a repo is built and tested* —
base image, OS/pip dependencies, and the test invocation. The PR row (clone
target via `repo`, `base_commit`, `patch`, `test_patch`) comes from the dataset;
the recipe supplies the rest.

Recipes live as data, one file per repo: `recipes/<org>/<name>.toml`. The file
path *is* the repo name, so there's nothing to keep in sync. Resolution is two
layers:
  top-level keys           → the repo default (covers most PRs of that repo)
  [instances.<id>] table   → patches only the fields that diverge for one PR

The `Recipe` dataclass below is the schema: the loader validates every file
against it (unknown/missing keys raise at import). To add an instance, drop a
TOML file in (new repo) or add nothing at all (a PR of a repo already covered).
"""

from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, fields, replace
from pathlib import Path

import tomllib


@dataclass(frozen=True)
class Recipe:
    base_image: str
    # apt packages installed before cloning (git is needed to clone/apply).
    system_packages: tuple[str, ...]
    # shell commands run as separate Docker RUN layers after `git checkout`,
    # e.g. installing the project and its test dependencies.
    build_commands: tuple[str, ...]
    # how the test suite is invoked inside /repo.
    test_command: str
    # optional broad suite command, used by run_instance.py --full-tests. The
    # default test_command stays the benchmark command.
    full_test_command: str | None = None
    # which log parser understands this command output: "unittest" | "pytest" |
    # "cargo" | "go" | "ctest" | "openssl-tap". Selected independently of
    # `language` (a language can have several runners, e.g. Python uses unittest
    # or pytest).
    parser: str = "unittest"
    # which patch-building adapter turns the row into fix/test patches
    # (pqc_bench.patching, dispatched here). Default "generic" keeps the dataset's
    # file-level split; "rust" re-derives it because Rust co-locates tests with
    # implementation. Kept separate from `parser` so patch behaviour isn't
    # coupled to test-output format.
    language: str = "generic"
    # Exact repo-relative paths forced into test_patch by the generic file-level
    # splitter. Use an [instances.<id>] override for narrow project-specific
    # support files, such as generated test templates whose path does not match
    # the normal test-file heuristic. The path must match a filename in that PR's
    # split; unmatched values fail before the Docker build.
    test_patch_files: tuple[str, ...] = ()
    # Exact repo-relative paths forced into patch (fix) by the generic splitter.
    # This is the mirror escape hatch for files the dataset classified as tests
    # but that are required as implementation/build support.
    fix_patch_files: tuple[str, ...] = ()
    # Exact repo-relative paths forced into test_patch by the Rust adapter.
    # Keep empty globally; use an [instances.<id>] override only when a specific
    # PR needs build metadata or another support file for base + test_patch to
    # compile. The path must match a filename in that PR's diff; unmatched values
    # fail before the Docker build. The generic Rust policy otherwise keeps
    # non-test files in patch.
    rust_test_patch_files: tuple[str, ...] = ()
    # Exact repo-relative paths kept *wholly* in patch (fix) by the Rust adapter,
    # skipping the co-located-test hunk peeling. The mirror of
    # rust_test_patch_files: use an [instances.<id>] override only when the generic
    # split mis-routes part of a src file (e.g. a production `#[derive]` *deletion*
    # that the derive-peeling heuristic mistakes for test support) and that file's
    # own `#[cfg(test)]` tests are irrelevant to the benchmark command. The path
    # must match a filename in the PR's diff and may not also appear in
    # rust_test_patch_files.
    rust_fix_patch_files: tuple[str, ...] = ()
    # override the clone URL; defaults to https://github.com/{repo}.git.
    repo_url: str | None = None

    def clone_url(self, repo: str) -> str:
        return self.repo_url or f"https://github.com/{repo}.git"

    def build_steps(self) -> str:
        """Render build_commands as newline-separated Dockerfile RUN lines."""
        return "\n".join(f"RUN {cmd}" for cmd in self.build_commands)


RECIPES_DIR = Path(__file__).resolve().parent.parent / "recipes"

_VALID = {f.name for f in fields(Recipe)}
_REQUIRED = {f.name for f in fields(Recipe) if f.default is MISSING}
_TUPLE_FIELDS = (
    "system_packages",
    "build_commands",
    "test_patch_files",
    "fix_patch_files",
    "rust_test_patch_files",
    "rust_fix_patch_files",
)


def _coerce_tuples(data: dict) -> dict:
    out = dict(data)
    for key in _TUPLE_FIELDS:
        if key in out:
            out[key] = tuple(out[key])
    return out


def _build_recipe(repo: str, data: dict, src: Path) -> Recipe:
    unknown = set(data) - _VALID
    if unknown:
        raise SystemExit(
            f"{src}: unknown key(s) {sorted(unknown)} for {repo!r}. "
            f"Valid: {sorted(_VALID)}"
        )
    missing = _REQUIRED - set(data)
    if missing:
        raise SystemExit(f"{src}: missing required key(s) {sorted(missing)} for {repo!r}")
    return Recipe(**_coerce_tuples(data))


def _validate_override(instance_id: str, override: dict, src: Path) -> dict:
    unknown = set(override) - _VALID
    if unknown:
        raise SystemExit(
            f"{src}: override [instances.{instance_id}] has unknown field(s) "
            f"{sorted(unknown)}. Valid: {sorted(_VALID)}"
        )
    if not override:
        raise SystemExit(f"{src}: override [instances.{instance_id}] is empty")
    return _coerce_tuples(override)


def load_recipes(recipes_dir: Path = RECIPES_DIR) -> tuple[dict[str, Recipe], dict[str, dict]]:
    """Scan `recipes_dir` for <org>/<name>.toml files; return (registry, overrides)."""
    if not recipes_dir.exists():
        raise SystemExit(f"Recipes dir not found: {recipes_dir}")
    registry: dict[str, Recipe] = {}
    overrides: dict[str, dict] = {}
    for path in sorted(recipes_dir.rglob("*.toml")):
        repo = path.relative_to(recipes_dir).with_suffix("").as_posix()
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        instances = data.pop("instances", {})
        registry[repo] = _build_recipe(repo, data, path)
        for instance_id, override in instances.items():
            if instance_id in overrides:
                raise SystemExit(f"duplicate override for instance {instance_id!r}")
            overrides[instance_id] = _validate_override(instance_id, override, path)
    return registry, overrides


REGISTRY, OVERRIDES = load_recipes()


def get_recipe(repo: str, instance_id: str | None = None) -> Recipe:
    try:
        base = REGISTRY[repo]
    except KeyError:
        known = ", ".join(sorted(REGISTRY)) or "(none)"
        raise SystemExit(
            f"No recipe for repo {repo!r}. Add recipes/<org>/<name>.toml.\n"
            f"Known repos: {known}"
        )
    override = OVERRIDES.get(instance_id) if instance_id else None
    return replace(base, **override) if override else base


def recipe_digest(recipe: Recipe) -> str:
    """Stable sha256 fingerprint of a resolved recipe.

    Covers everything that determines how an instance is built and tested
    (base image, packages, build/test commands, parser, language). Lets a frozen
    row record which recipe produced it and detect later recipe drift.
    """
    import hashlib

    payload = json.dumps(
        {f.name: getattr(recipe, f.name) for f in fields(Recipe)},
        sort_keys=True,
        default=list,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
