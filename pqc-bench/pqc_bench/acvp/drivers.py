"""Driver definitions: the one repo-specific part of ACVP validation.

A *driver* is a small program, written in the repo's own language, that turns
NIST's `prompt.json` into a `response.json`. Everything else in this package is
algorithm- and language-agnostic; the driver absorbs the fact that no two
crypto libraries expose the same API.

Drivers are data, one TOML file per repo at `acvp/drivers/<org>/<name>.toml`,
exactly like `recipes/`. The file path *is* the repo name, so there is nothing
to keep in sync, and the loader validates every file at import.

## interface_stability — the field that decides what you may grade

    "strong"  the driver calls a stable contract that either already exists at
              the base commit or is explicitly included in the enforced,
              model-visible issue. A patch cannot rename those symbols without
              breaking a contract it received. Safe for model-patch verification.

    "weak"    the driver names symbols the gold patch introduces. A correct
              implementation using different names scores NOT_RUN. Use these
              drivers to validate instances (where the gold patch is fixed and
              known), never to grade model output.

The distinction is not cosmetic: grading a model patch with a "weak" driver
produces false negatives that look exactly like real conformance failures.
`service.validate()` enforces it when `require_strong_interface` is set.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path

from pqc_bench.model_visible_issue import ISSUES_DIR, require_prompt_contract

import tomllib

from pqc_bench.paths import DRIVERS_DIR

STRONG = "strong"
WEAK = "weak"
_STABILITIES = frozenset({STRONG, WEAK})
BASE_CONTRACT = "base"
PROMPT_CONTRACT = "prompt"
GOLD_CONTRACT = "gold"
_CONTRACTS = frozenset({BASE_CONTRACT, PROMPT_CONTRACT, GOLD_CONTRACT})

# Placeholder the `run` command may use for the prompt path inside the container.
PROMPT_PLACEHOLDER = "{prompt}"

# A group may omit an attribute entirely. Drivers can name this marker in an
# allowed-value list when their supported scope crosses differently shaped
# ACVP groups (for example, ML-DSA external groups have `preHash` while
# internal groups have `externalMu`).
MISSING_GROUP_ATTRIBUTE = "<missing>"


@dataclass(frozen=True)
class Driver:
    """How to build and run one repo's adapter for one ACVP vector set."""

    # Repo this driver belongs to, e.g. "cloudflare/circl".
    repo: str
    # ACVP vector-set directory name, e.g. "ML-KEM-keyGen-FIPS203".
    algorithm: str
    # Driver source, relative to acvp/drivers/, host-mounted at run time so it
    # never enters the image a model is given.
    source: str
    # Absolute path the source is copied to inside the container.
    dest: str
    # Shell command that compiles the driver. Empty for interpreted languages.
    build: str
    # Shell command that runs it; must contain {prompt} and print JSON to stdout.
    run: str
    # See the module docstring. Governs whether model patches may be graded.
    interface_stability: str
    # Why that stability was assigned and where the contract is declared.
    interface_note: str = ""
    # A prompt contract is present in an enforced model-visible issue; a gold
    # contract is diagnostic-only.
    interface_contract: str = BASE_CONTRACT
    # Exact instance whose enforced issue supplies a prompt contract. Empty for
    # base/gold contracts. Structured separately from the human-readable note
    # so the loader can verify the claim rather than trusting prose.
    interface_issue: str = ""
    # Optional allowlist over test-group attributes, e.g.
    #   {"function": ("encapsulation", "decapsulation")}
    #   {"signatureInterface": ("external",), "preHash": ("pure",)}
    # A group runs when every named attribute holds one of its allowed values.
    # MISSING_GROUP_ATTRIBUTE explicitly matches an absent attribute.
    # Empty means "every group in the set".
    #
    # Keyed by attribute rather than hardcoding `function` because ACVP sets
    # scope on different fields: encapDecap splits by function, sigVer by
    # signature interface and pre-hashing.
    #
    # This mirrors how ACVP works: an implementation *registers* what it
    # supports, and modes it never claimed are not run against it. Excluded
    # groups are reported explicitly rather than silently dropped, so declaring
    # a narrow scope records a gap instead of hiding one.
    group_filter: dict[str, tuple[object, ...]] = field(default_factory=dict)
    # Why the scope is narrowed. Required whenever group_filter is set, so a
    # narrowed scope always carries its justification.
    scope_note: str = ""
    # Why this entire vector set cannot be exercised. Unlike a missing driver,
    # this registers the set and records every published case as excluded in a
    # NOT_RUN report. Mutually exclusive with group_filter.
    unsupported_reason: str = ""
    # Some frozen gold patches need a context-free retry because their test
    # and implementation hunks were split apart. This is an instance-specific
    # compatibility exception, never permission to relax evaluated patches.
    relax_gold_patch_context: bool = False

    def source_path(self, drivers_dir: Path = DRIVERS_DIR) -> Path:
        return drivers_dir / self.source

    def command(self, prompt_path: str) -> str:
        """Full shell command: build (if any), then run against `prompt_path`."""
        run = self.run.replace(PROMPT_PLACEHOLDER, prompt_path)
        return f"{self.build} && {run}" if self.build else run


_OPTIONAL = {
    "interface_note", "interface_contract", "interface_issue",
    "group_filter", "scope_note", "unsupported_reason",
    "relax_gold_patch_context",
}
_EXECUTION_FIELDS = {"source", "dest", "build", "run"}
_REQUIRED = {
    f.name for f in fields(Driver)
    if f.name not in {"repo", "algorithm"} | _OPTIONAL
}


def _build_driver(
    repo: str, algorithm: str, data: dict, src: Path, issues_dir: Path
) -> Driver:
    unknown = set(data) - _REQUIRED - _OPTIONAL
    if unknown:
        raise SystemExit(
            f"{src}: unknown key(s) {sorted(unknown)} in "
            f"[vector_sets.\"{algorithm}\"]. Valid: {sorted(_REQUIRED | _OPTIONAL)}"
        )
    unsupported_reason = data.get("unsupported_reason", "")
    if not isinstance(unsupported_reason, str):
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] unsupported_reason must be a string"
        )
    unsupported_reason = unsupported_reason.strip()
    relax_gold_patch_context = data.get("relax_gold_patch_context", False)
    if type(relax_gold_patch_context) is not bool:
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] "
            "relax_gold_patch_context must be a boolean"
        )
    required = _REQUIRED - _EXECUTION_FIELDS if unsupported_reason else _REQUIRED
    missing = required - set(data)
    if missing:
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] is missing {sorted(missing)}"
        )
    if unsupported_reason:
        redundant = _EXECUTION_FIELDS & set(data)
        if redundant:
            raise SystemExit(
                f"{src}: [vector_sets.\"{algorithm}\"] is wholly unsupported; "
                f"remove unused execution field(s) {sorted(redundant)}"
            )
        data = {**dict.fromkeys(_EXECUTION_FIELDS, ""), **data}

    stability = data["interface_stability"]
    if stability not in _STABILITIES:
        raise SystemExit(
            f"{src}: interface_stability must be one of {sorted(_STABILITIES)}, "
            f"got {stability!r}"
        )
    contract = data.get(
        "interface_contract", BASE_CONTRACT if stability == STRONG else GOLD_CONTRACT
    )
    if contract not in _CONTRACTS:
        raise SystemExit(
            f"{src}: interface_contract must be one of {sorted(_CONTRACTS)}, "
            f"got {contract!r}"
        )
    if stability == STRONG and contract == GOLD_CONTRACT:
        raise SystemExit(f"{src}: a gold-only contract cannot be interface_stability=strong")
    if stability == WEAK and contract != GOLD_CONTRACT:
        raise SystemExit(f"{src}: a weak driver must use interface_contract=gold")
    interface_issue = data.get("interface_issue", "")
    if contract == PROMPT_CONTRACT:
        if not data.get("interface_note", "").strip():
            raise SystemExit(
                f"{src}: a prompt contract must explain its model-visible issue"
            )
        if not isinstance(interface_issue, str) or not interface_issue.strip():
            raise SystemExit(
                f"{src}: a prompt contract must set interface_issue to its "
                "enforced instance ID"
            )
        interface_issue = interface_issue.strip()
        try:
            require_prompt_contract(interface_issue, issues_dir)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"{src}: invalid prompt contract: {exc}") from exc
    elif interface_issue:
        raise SystemExit(
            f"{src}: interface_issue is valid only with interface_contract=prompt"
        )
    data = dict(
        data, interface_contract=contract, interface_issue=interface_issue
    )
    if data.get("group_filter") and not data.get("scope_note", "").strip():
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] sets `group_filter` but no "
            "`scope_note`. A narrowed scope must say why, so an excluded mode "
            "is a recorded gap rather than a hidden one."
        )
    if unsupported_reason and data.get("group_filter"):
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] cannot set both "
            "unsupported_reason and group_filter"
        )
    data = dict(
        data,
        unsupported_reason=unsupported_reason,
        relax_gold_patch_context=relax_gold_patch_context,
    )
    if not unsupported_reason and PROMPT_PLACEHOLDER not in data["run"]:
        raise SystemExit(
            f"{src}: [vector_sets.\"{algorithm}\"] run command must contain "
            f"{PROMPT_PLACEHOLDER}, so the harness can point it at the vectors"
        )
    if "group_filter" in data:
        raw = data["group_filter"]
        if not isinstance(raw, dict) or not raw:
            raise SystemExit(
                f"{src}: [vector_sets.\"{algorithm}\"] group_filter must be a "
                "non-empty table of attribute = [allowed, values]"
            )
        data = dict(data, group_filter={k: tuple(v) for k, v in raw.items()})
    return Driver(repo=repo, algorithm=algorithm, **data)


def load_drivers(
    drivers_dir: Path = DRIVERS_DIR, issues_dir: Path = ISSUES_DIR
) -> dict[tuple[str, str], Driver]:
    """Scan `drivers_dir` for <org>/<name>.toml; return {(repo, algorithm): Driver}."""
    if not drivers_dir.exists():
        return {}
    registry: dict[tuple[str, str], Driver] = {}
    # Only <org>/<name>.toml is a registry file. Deeper TOML files belong to a
    # driver's own sources, such as a Rust driver crate's Cargo.toml.
    for path in sorted(drivers_dir.glob("*/*.toml")):
        repo = path.relative_to(drivers_dir).with_suffix("").as_posix()
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        vector_sets = data.pop("vector_sets", None)
        if data:
            raise SystemExit(
                f"{path}: unexpected top-level key(s) {sorted(data)}. "
                "Everything belongs under [vector_sets.\"<ALGORITHM>\"]."
            )
        if not vector_sets:
            raise SystemExit(f"{path}: no [vector_sets.\"<ALGORITHM>\"] table defined")
        for algorithm, spec in vector_sets.items():
            registry[(repo, algorithm)] = _build_driver(
                repo, algorithm, spec, path, issues_dir
            )
    return registry


REGISTRY = load_drivers()


def for_repo(repo: str, registry: dict | None = None) -> tuple[Driver, ...]:
    """Every driver available for a repo, sorted by algorithm."""
    reg = REGISTRY if registry is None else registry
    return tuple(d for (r, _), d in sorted(reg.items()) if r == repo)


def get_driver(repo: str, algorithm: str, registry: dict | None = None) -> Driver:
    reg = REGISTRY if registry is None else registry
    try:
        return reg[(repo, algorithm)]
    except KeyError:
        have = ", ".join(d.algorithm for d in for_repo(repo, reg)) or "(none)"
        raise SystemExit(
            f"No ACVP driver for repo {repo!r} + vector set {algorithm!r}.\n"
            f"Drivers present for this repo: {have}\n"
            f"Add one at acvp/drivers/{repo}.toml"
        ) from None
