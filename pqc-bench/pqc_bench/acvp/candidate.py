"""Grade one candidate patch on the full `acvp_issue` ACVP scope.

`run_acvp.py --patch` grades a candidate on the *registered* scope: one vector
set per call, with each driver's `group_filter` still excluding the 1,611
published cases the original PR interfaces cannot reach. The conformance task
(`acvp_issue`) specifies the enabled vector sets. ML-DSA sigGen FIPS204-tr1
is enabled per instance once its seed adapter is calibrated. So far only the frozen diagnostic
scripts in `acvp/experiments/` reached the rest, and those apply gold plus the
reference `acvp_patch` and take no candidate.

This module grades a candidate on that full scope:

* every vector set of the instance's algorithm families, with no group filter;
* the registered drivers, plus the driver injections and command overrides
  that the frozen experiment scripts apply. The injections are imported from
  those scripts, not copied, and `tests/test_acvp_candidate.py` checks that they
  still reproduce the digests recorded in their evidence. The one exception is
  `openjdk__jdk-21364`, whose frozen runner is a standalone request generator
  with no reusable driver injection (see `JDK_21364_INJECTIONS`);
* one `--network none` container per instance from `--image`. Only the
  candidate is applied on top of `base_commit`, with no `test_patch`. The
  container must report `git rev-parse HEAD == base_commit` first;
* prompts only inside the container. `expectedResults.json` stays on the host;
* the vector sets run one after another, each with its own install, build and
  driver-run stage. Timings, build logs, driver logs and raw responses are kept;
* the container is named and removed with `docker rm -f` in a `finally` block,
  including after a timeout or an interrupt.

Per-vector-set states:

    COMPLETED      graded; every published case has a verdict
    NOT_RUN        the driver reported the interface absent (scored 0, counted
                   separately as not_run)
    SETUP_ERROR    the candidate patch did not apply (scored 0)
    BUILD_ERROR    the driver build, or a driver run that compiles the candidate,
                   exited non-zero (scored 0)
    TIMEOUT        the instance deadline passed before this set finished
                   (scored 0)
    HARNESS_ERROR  our tooling failed: docker, image, base-commit mismatch,
                   staging, or unusable driver output. Not a score; re-grade.

The overall `status` is HARNESS_ERROR if any set hit a harness fault, PASSED if
`passed_total == published_total`, and FAILED otherwise.

`--gold-plus-acvp` grades the reference: `patch`, then `acvp_patch`, from the
manifest row. It is the calibration for this mode and must score
`published_total` on every instance. The original 15-task scope totals 9,591;
each ML-DSA instance enabled for tr1 adds 720 cases (15,351 when all eight
are enabled). Historical experiment evidence retains its original scope.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Callable

from pqc_bench.acvp import drivers as drivers_mod
from pqc_bench.acvp import grading
from pqc_bench.acvp import vectors as vectors_mod
from pqc_bench.acvp.drivers import Driver
from pqc_bench.acvp.service import (
    APPLY_PATCH,
    DEPS_MOUNT,
    DRIVERS_MOUNT,
    VECTORS_MOUNT,
    _last_meaningful_line,
)
from pqc_bench.paths import ACVP_DIR, BENCH, DEPS_DIR, DRIVERS_DIR, VECTORS_DIR

SCHEMA_VERSION = 1
DEFAULT_MANIFEST = BENCH / "instances.jsonl"
DEFAULT_TIMEOUT_SECONDS = 7200
EXPERIMENTS_DIR = ACVP_DIR / "experiments"
EVIDENCE_DIR = ACVP_DIR / "findings" / "evidence"
PATCHES_MOUNT = "/acvp/patches"
CONTAINER_LABEL = "pqcbench.acvp-candidate"

# The vector revision every count below was measured on. Each loaded set must
# also pass the digest check in vectors.load().
VECTORS_COMMIT = "975de31eb83d87039ec88934fdc47d8c312b892d"

FAMILY_SETS: dict[str, tuple[str, ...]] = {
    "ML-KEM": ("ML-KEM-keyGen-FIPS203", "ML-KEM-encapDecap-FIPS203",
               "ML-KEM-encapDecap-FIPS203-tr1"),
    "ML-DSA": ("ML-DSA-keyGen-FIPS204", "ML-DSA-sigGen-FIPS204",
               "ML-DSA-sigVer-FIPS204"),
    "SLH-DSA": ("SLH-DSA-keyGen-FIPS205", "SLH-DSA-sigGen-FIPS205",
                "SLH-DSA-sigVer-FIPS205"),
}

# Published cases per vector set at VECTORS_COMMIT (acvp/findings/coverage.json).
PUBLISHED_CASES: dict[str, int] = {
    "ML-KEM-keyGen-FIPS203": 75,
    "ML-KEM-encapDecap-FIPS203": 165,
    "ML-KEM-encapDecap-FIPS203-tr1": 195,
    "ML-DSA-keyGen-FIPS204": 75,
    "ML-DSA-sigGen-FIPS204": 360,
    "ML-DSA-sigGen-FIPS204-tr1": 720,
    "ML-DSA-sigVer-FIPS204": 180,
    "SLH-DSA-keyGen-FIPS205": 120,
    "SLH-DSA-sigGen-FIPS205": 624,
    "SLH-DSA-sigVer-FIPS205": 504,
}

# Vector-set states. See the module docstring.
COMPLETED = "COMPLETED"
NOT_RUN = "NOT_RUN"
SETUP_ERROR = "SETUP_ERROR"
BUILD_ERROR = "BUILD_ERROR"
TIMEOUT = "TIMEOUT"
HARNESS_ERROR = "HARNESS_ERROR"
SCORED_FAILURES = frozenset({SETUP_ERROR, BUILD_ERROR, TIMEOUT})

# Overall statuses.
PASSED = "PASSED"
FAILED = "FAILED"

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_HARNESS_ERROR = 3
EXIT_CONFIG_ERROR = 4

NO_ANSWER = "driver produced no answer for this case"


class ConfigError(Exception):
    """The run cannot start: the inputs are wrong, nothing was graded."""


# ---------------------------------------------------------------------------
# Full-scope profiles: which injections reach every published case.
# ---------------------------------------------------------------------------

Injections = dict[str, Callable[[str], str]]
Overrides = dict[str, dict[str, str]]


def _no_injection(_module: ModuleType | None) -> tuple[Injections, Overrides]:
    return {}, {}


def _openssl_make_errors(_module: ModuleType | None) -> tuple[Injections, Overrides]:
    """OpenSSL split tasks: regenerate error metadata before building, and cap jobs.

    The ML-DSA boundary of PR #26715 references two provider reason codes whose
    generated definitions land later in the series, so the driver runs OpenSSL's
    own `make errors` after Configure. It supplies no algorithm implementation.
    """
    def build_setup(source: str) -> str:
        anchor = 'make -j"$(nproc)"'
        if source.count(anchor) != 1:
            raise ValueError("OpenSSL driver build anchor changed")
        return source.replace(anchor, "make errors 1>&2\nmake -j4")

    return {"openssl/openssl/pqc_acvp.sh": build_setup}, {}


def _single_driver(module: ModuleType) -> tuple[Injections, Overrides]:
    """circl / RustCrypto / Pascal external-mu runners: one `inject` function."""
    return {module.DRIVER: module.inject}, {}


def _liboqs_external_mu(module: ModuleType) -> tuple[Injections, Overrides]:
    """liboqs_external_mu.py builds its two injections inside `__main__`.

    They are rebuilt here from the constants it exports, in the same order.
    The evidence-digest test fails if this ever diverges from the recorded run.
    """
    return {
        module.HELPER: module._apply(
            module.HELPER,
            ((module.HELPER_DECLS_OLD, module.HELPER_DECLS_NEW),
             (module.HELPER_BRANCH_OLD, module.HELPER_BRANCH_NEW))),
        module.ADAPTER: module._apply(
            module.ADAPTER,
            ((module.ADAPTER_SUPPORTED_OLD, module.ADAPTER_SUPPORTED_NEW),
             (module.ADAPTER_FLAG_OLD, module.ADAPTER_FLAG_NEW),
             (module.ADAPTER_SIGN_OLD, module.ADAPTER_SIGN_NEW),
             (module.ADAPTER_VERIFY_OLD, module.ADAPTER_VERIFY_NEW))),
    }, {}


def _orion_dk_bytes(module: ModuleType) -> tuple[Injections, Overrides]:
    return ({module.DRIVER: module._apply(module.DRIVER, module.DRIVER_REPLACEMENTS)},
            dict(module.REGISTRY_OVERRIDES))


def _botan_expanded_keys(module: ModuleType) -> tuple[Injections, Overrides]:
    return ({module.HELPER: module._apply(module.HELPER, module.HELPER_REPLACEMENTS),
             module.ADAPTER: module._apply(module.ADAPTER, module.ADAPTER_REPLACEMENTS)},
            dict(module.REGISTRY_OVERRIDES))


def _full_scope_experiment(module: ModuleType) -> tuple[Injections, Overrides]:
    """full_scope.py runners export `experiment()`; reuse it directly."""
    experiment = module.experiment()
    return dict(experiment.injections), dict(experiment.driver_overrides)


def _replace_once(label: str, replacements: tuple[tuple[str, str], ...]):
    def inject(text: str) -> str:
        for old, new in replacements:
            if text.count(old) != 1:
                raise ConfigError(f"{label}: {text.count(old)} matches for "
                                  f"{old.strip().splitlines()[0]!r}")
            text = text.replace(old, new)
        return text
    return inject


# openjdk__jdk-21364. The frozen openjdk_external_mu.py generates requests on the
# host and drives MlDsaHelper itself, so it exposes no driver injection to
# reuse. Its helper rewrite is reproduced here byte for byte (the test suite
# asserts both strings occur verbatim in the frozen script). The registered Perl
# adapter is then routed to it for externalMu groups: SIGNMU/VERIFYMU take the
# published 64-byte mu exactly as the frozen requests do, and are the
# `signInternal(true, ...)` / `verifyInternal(true, ...)` overloads that
# acvp_issue declares. This adapter routing is new and has no recorded evidence;
# the --gold-plus-acvp calibration is what validates it.
JDK_HELPER = "openjdk/jdk/MlDsaHelper.java"
JDK_ADAPTER = "openjdk/jdk/ml_dsa_acvp.pl"
JDK_HELPER_OLD = '            case "KEYGEN": {'
JDK_HELPER_NEW = '''            case "SIGNMU": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                return ok(dsa.sigEncode(dsa.signInternal(true, bytes(w[3]), bytes(w[4]), bytes(w[2]))));
            }
            case "VERIFYMU": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                try {
                    return verdict(dsa.verifyInternal(true, bytes(w[2]), bytes(w[3]), bytes(w[4])));
                } catch (SignatureException e) {
                    return verdict(false);
                }
            }
            case "KEYGEN": {'''
JDK_ADAPTER_REPLACEMENTS = (
    ("    return 0 if $group->{externalMu};\n",
     "    # Full-scope candidate grading: externalMu groups use the supplied-mu\n"
     "    # overloads declared in acvp_issue (SIGNMU / VERIFYMU below).\n"),
    ("        ($out{signature}) = $ask->('SIGN', $name, $test->{sk}, "
     "message_prime($ask, $group, $test), $rnd);\n",
     "        ($out{signature}) = $group->{externalMu}\n"
     "            ? $ask->('SIGNMU', $name, $test->{sk}, token($test->{mu}), $rnd)\n"
     "            : $ask->('SIGN', $name, $test->{sk}, "
     "message_prime($ask, $group, $test), $rnd);\n"),
    ("        my ($passed) = $ask->('VERIFY', $name, $test->{pk}, "
     "message_prime($ask, $group, $test), $test->{signature});\n",
     "        my ($passed) = $group->{externalMu}\n"
     "            ? $ask->('VERIFYMU', $name, $test->{pk}, token($test->{mu}), "
     "$test->{signature})\n"
     "            : $ask->('VERIFY', $name, $test->{pk}, "
     "message_prime($ask, $group, $test), $test->{signature});\n"),
)


def _jdk_21364(_module: ModuleType | None) -> tuple[Injections, Overrides]:
    return {
        JDK_HELPER: _replace_once(JDK_HELPER, ((JDK_HELPER_OLD, JDK_HELPER_NEW),)),
        JDK_ADAPTER: _replace_once(JDK_ADAPTER, JDK_ADAPTER_REPLACEMENTS),
    }, {}


@dataclass(frozen=True)
class Profile:
    """How one instance reaches every published case of its algorithms."""

    instance_id: str
    repo: str
    families: tuple[str, ...]
    # Cases graded by the registered (PR-scope) drivers; for documentation and
    # the 7,980 cross-check only.
    registered_cases: int
    # Frozen experiment script whose injections are reused, and the function
    # that extracts them. `runner=None` means no script is imported.
    runner: str | None = None
    recipe: Callable[[ModuleType | None], tuple[Injections, Overrides]] = _no_injection
    # The frozen script and evidence that recorded this full scope, if any.
    provenance: str | None = None
    evidence: str | None = None
    # Opt in per instance after its seed-key adapter has been calibrated.
    seed_adapter: str = ""

    @property
    def algorithms(self) -> tuple[str, ...]:
        sets = tuple(a for family in self.families for a in FAMILY_SETS[family])
        return sets + (("ML-DSA-sigGen-FIPS204-tr1",) if self.seed_adapter else ())

    @property
    def published_cases(self) -> int:
        return sum(PUBLISHED_CASES[a] for a in self.algorithms)


def _profile(instance_id, repo, families, registered, runner=None, recipe=_no_injection,
             provenance=None, evidence=None, seed_adapter="") -> tuple[str, Profile]:
    return instance_id, Profile(
        instance_id, repo, tuple(families), registered, runner, recipe,
        provenance or runner, evidence, seed_adapter)


PROFILES: dict[str, Profile] = dict([
    # Registered scope is already complete: no injection.
    _profile("openjdk__jdk-21478", "openjdk/jdk", ["ML-KEM"], 435),
    # OpenSSL #26715 split by algorithm (-a ML-DSA, -b ML-KEM); the combined task is retired.
    _profile("openssl__openssl-26715-a", "openssl/openssl", ["ML-DSA"], 615,
             recipe=_openssl_make_errors, seed_adapter="openssl"),
    _profile("openssl__openssl-26715-b", "openssl/openssl", ["ML-KEM"], 435,
             recipe=_openssl_make_errors),
    _profile("vlang__v-26711", "vlang/v", ["ML-DSA"], 615, seed_adapter="vlang"),
    _profile("cloudflare__circl-512", "cloudflare/circl", ["SLH-DSA"], 1248),
    # Key handling (key_handling.py runners).
    _profile("cloudflare__circl-470", "cloudflare/circl", ["ML-KEM"], 375,
             "circl_dk_check.py", _no_injection,
             evidence="cloudflare__circl-470/decapsulation-key-check-experiment.json"),
    _profile("orion-rs__orion-431", "orion-rs/orion", ["ML-KEM"], 360,
             "orion_dk_bytes.py", _orion_dk_bytes,
             evidence="orion-rs__orion-431/decapsulation-key-bytes-experiment.json"),
    _profile("randombit__botan-3893", "randombit/botan", ["ML-KEM"], 240,
             "botan_expanded_keys.py", _botan_expanded_keys,
             evidence="randombit__botan-3893/expanded-private-keys-experiment.json"),
    # External mu (external_mu.py runners).
    _profile("cloudflare__circl-480", "cloudflare/circl", ["ML-DSA"], 480,
             "circl_external_mu.py", _single_driver,
             evidence="cloudflare__circl-480/external-mu-experiment.json", seed_adapter="circl"),
    _profile("RustCrypto__signatures-877", "RustCrypto/signatures", ["ML-DSA"], 480,
             "rustcrypto_external_mu.py", _single_driver,
             evidence="RustCrypto__signatures-877/external-mu-experiment.json", seed_adapter="rustcrypto"),
    _profile("Xor-el__CryptoLib4Pascal-115", "Xor-el/CryptoLib4Pascal", ["ML-DSA"], 480,
             "pascal_external_mu.py", _single_driver,
             evidence="Xor-el__CryptoLib4Pascal-115/external-mu-experiment.json", seed_adapter="pascal"),
    _profile("open-quantum-safe__liboqs-1919", "open-quantum-safe/liboqs", ["ML-DSA"], 480,
             "liboqs_external_mu.py", _liboqs_external_mu,
             evidence="open-quantum-safe__liboqs-1919/external-mu-experiment.json", seed_adapter="liboqs"),
    _profile("openjdk__jdk-21364", "openjdk/jdk", ["ML-DSA"], 480,
             None, _jdk_21364, provenance="openjdk_external_mu.py",
             evidence="openjdk__jdk-21364/external-mu-experiment.json", seed_adapter="jdk"),
    # Every published case at once (full_scope.py runners).
    _profile("orion-rs__orion-654", "orion-rs/orion", ["ML-DSA"], 345,
             "orion_dsa_full.py", _full_scope_experiment,
             evidence="orion-rs__orion-654/full-scope-experiment.json", seed_adapter="orion"),
    _profile("open-quantum-safe__liboqs-2175", "open-quantum-safe/liboqs", ["SLH-DSA"], 912,
             "liboqs_slh_full.py", _full_scope_experiment,
             evidence="open-quantum-safe__liboqs-2175/full-scope-experiment.json"),
])


def load_runner(name: str, experiments_dir: Path = EXPERIMENTS_DIR) -> ModuleType:
    """Import a frozen experiment script by file name without running it.

    The scripts import their shared runners by sibling name, so their directory
    must be on sys.path. Only module-level definitions execute; every script
    keeps its Docker work under `if __name__ == "__main__"`.
    """
    if str(experiments_dir) not in sys.path:
        sys.path.insert(0, str(experiments_dir))
    path = experiments_dir / name
    spec = importlib.util.spec_from_file_location(f"_acvp_frozen_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ConfigError(f"cannot import frozen experiment {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def profile_injections(profile: Profile) -> tuple[Injections, Overrides]:
    module = load_runner(profile.runner) if profile.runner else None
    injections, overrides = profile.recipe(module)
    if profile.seed_adapter:
        from importlib import import_module
        adapter = import_module(f"pqc_bench.acvp.seed_adapters.{profile.seed_adapter}")
        injections = dict(injections)
        for relative, transform in adapter.INJECTIONS.items():
            previous = injections.get(relative, lambda source: source)
            injections[relative] = lambda source, first=previous, second=transform: second(first(source))
        # A full-scope command override (e.g. Orion) applies to both sigGen revisions.
        overrides = dict(overrides)
        if "ML-DSA-sigGen-FIPS204" in overrides:
            overrides["ML-DSA-sigGen-FIPS204-tr1"] = overrides["ML-DSA-sigGen-FIPS204"]
    return injections, overrides


# ---------------------------------------------------------------------------
# Planning and staging (host only, no Docker).
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SetPlan:
    algorithm: str
    registered: Driver
    driver: Driver           # what actually runs: registered + override, full scope
    overridden: bool


def plan_sets(profile: Profile, overrides: Overrides,
              registry: dict | None = None) -> list[SetPlan]:
    plans = []
    for algorithm in profile.algorithms:
        try:
            registered = drivers_mod.get_driver(profile.repo, algorithm, registry)
        except SystemExit as exc:
            raise ConfigError(str(exc)) from None
        override = overrides.get(algorithm)
        if registered.unsupported_reason and override is None:
            raise ConfigError(
                f"{algorithm} is registered unsupported for {profile.repo} and the "
                "full-scope profile supplies no command override")
        # Full scope: no group filter, no unsupported marker. The override (as
        # in the frozen key_handling/full_scope runners) supplies command fields.
        driver = replace(registered, **(override or {}), group_filter={},
                         scope_note="", unsupported_reason="")
        plans.append(SetPlan(algorithm, registered, driver, override is not None))
    return plans


def stage_drivers(injections: Injections, destination: Path,
                  drivers_dir: Path = DRIVERS_DIR) -> dict[str, str]:
    """Copy acvp/drivers and apply the injections; return injected digests."""
    shutil.copytree(drivers_dir, destination)
    applied = {}
    for relative, transform in sorted(injections.items()):
        path = destination / relative
        original = path.read_text(encoding="utf-8")
        try:
            injected = transform(original)
        except SystemExit as exc:  # the frozen _apply/inject helpers exit on a miss
            raise ConfigError(f"injection for {relative} failed: {exc}") from None
        if injected == original:
            raise ConfigError(f"injection for {relative} changed nothing")
        path.write_text(injected, encoding="utf-8")
        applied[relative] = hashlib.sha256(injected.encode()).hexdigest()
    return applied


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def interface_contract(row: dict) -> dict:
    """Bind the run to the model-visible `acvp_issue`, not `issues/<id>.md`."""
    issue = row.get("acvp_issue")
    if not isinstance(issue, dict) or not issue.get("interface"):
        raise ConfigError(
            f"{row.get('instance_id')}: manifest row has no acvp_issue interface; "
            "candidate full-scope grading is defined only against acvp_issue")
    canonical = json.dumps(issue, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":")).encode()
    return {
        "source": "acvp_issue",
        "sha256": _sha256(canonical),
        "interface": [entry.get("name", "") for entry in issue["interface"]],
    }


# ---------------------------------------------------------------------------
# Docker.
# ---------------------------------------------------------------------------

class Docker:
    """The few docker CLI calls this module makes. Replaced by a fake in tests."""

    def __init__(self, binary: str = "docker") -> None:
        self.binary = binary

    def start(self, name: str, image: str, mounts: list[tuple[Path, str]],
              timeout: float) -> subprocess.CompletedProcess:
        argv = [self.binary, "run", "-d", "--pull", "never", "--name", name,
                "--network", "none", "--label", f"{CONTAINER_LABEL}=1"]
        for host, container in mounts:
            argv += ["-v", f"{host}:{container}:ro"]
        argv += [image, "sh", "-c", "exec tail -f /dev/null"]
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)

    def exec(self, name: str, script: str, stdout, stderr, timeout: float) -> int:
        """Run `script` in the container; raises subprocess.TimeoutExpired."""
        return subprocess.run([self.binary, "exec", name, "sh", "-c", script],
                              stdout=stdout, stderr=stderr, timeout=timeout).returncode

    def remove(self, name: str) -> None:
        subprocess.run([self.binary, "rm", "-f", name], capture_output=True, timeout=300)

    def image_id(self, image: str) -> str:
        try:
            proc = subprocess.run(
                [self.binary, "image", "inspect", "--format={{.Id}}", image],
                capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return proc.stdout.strip() if proc.returncode == 0 else ""


# ---------------------------------------------------------------------------
# Grading one response.
# ---------------------------------------------------------------------------

def _answer_identity_problem(document: object) -> str | None:
    """A duplicate or non-integer case identifier, which grading.grade would hide."""
    if not isinstance(document, dict) or not isinstance(document.get("testGroups"), list):
        return None  # structural problems are reported by grading.grade
    seen = set()
    for group in document["testGroups"]:
        if not isinstance(group, dict) or not isinstance(group.get("tests"), list):
            return None
        for test in group["tests"]:
            if not isinstance(test, dict):
                return None
            key = (group.get("tgId"), test.get("tcId"))
            if any(type(value) is not int for value in key):
                return None
            if key in seen:
                return f"duplicate answer for tgId={key[0]} tcId={key[1]}"
            seen.add(key)
    return None


def grade_response(text: str, vector_set) -> dict:
    """Classify and grade one driver response against every published case."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return {"state": HARNESS_ERROR,
                "detail": f"driver exited 0 but produced unusable JSON: {exc}"}
    reason = grading.not_run_reason(document)
    if reason is not None:
        return {"state": NOT_RUN, "detail": reason}
    problem = _answer_identity_problem(document)
    if problem:
        return {"state": HARNESS_ERROR, "detail": f"driver output: {problem}"}
    try:
        results = grading.grade(document, vector_set.expected_results)
    except grading.ResponseFormatError as exc:
        return {"state": HARNESS_ERROR,
                "detail": f"driver output is not a usable ACVP response: {exc}"}
    if len(results) != vector_set.case_count:
        return {"state": HARNESS_ERROR,
                "detail": f"expected results hold {len(results)} cases, prompt "
                          f"publishes {vector_set.case_count}"}
    return {"state": COMPLETED, "detail": "", "results": results}


# ---------------------------------------------------------------------------
# The run.
# ---------------------------------------------------------------------------

@dataclass
class SetResult:
    algorithm: str
    published: int
    vectors_commit: str = ""
    state: str = HARNESS_ERROR
    detail: str = ""
    failed_stage: str = ""
    results: list = field(default_factory=list)
    timings: dict = field(default_factory=dict)
    logs: dict = field(default_factory=dict)

    def to_dict(self, plan: SetPlan) -> dict:
        graded = len(self.results) if self.state == COMPLETED else 0
        passed = sum(r.passed for r in self.results) if graded else 0
        not_run = self.published if self.state == NOT_RUN else 0
        errored = self.published - graded - not_run
        return {
            "algorithm": self.algorithm,
            "state": self.state,
            "scored": self.state != HARNESS_ERROR,
            "detail": self.detail,
            "failed_stage": self.failed_stage,
            "published": self.published,
            "graded": graded,
            "passed": passed,
            "failed": graded - passed,
            "excluded": 0,
            "not_run": not_run,
            # Published cases lost to SETUP/BUILD/TIMEOUT/HARNESS (no verdict).
            "errored": errored,
            "unanswered": sum(r.detail == NO_ANSWER for r in self.results) if graded else 0,
            "vectors_commit": self.vectors_commit,
            "driver": {
                "source": plan.driver.source, "dest": plan.driver.dest,
                "build": plan.driver.build, "run": plan.driver.run,
                "registered_group_filter": {
                    k: list(v) for k, v in plan.registered.group_filter.items()},
                "registered_unsupported": bool(plan.registered.unsupported_reason),
                "command_override": plan.overridden,
            },
            "timings": self.timings,
            "logs": self.logs,
            "cases": [r.to_dict() for r in self.results] if graded else [],
        }


class _Deadline:
    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def remaining(self) -> float:
        left = self.end - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired("deadline", 0)
        return left


def _stage(timings: dict, name: str):
    """Context manager recording wall time of one stage into `timings`."""
    class _Timer:
        def __enter__(self):
            self.start = time.monotonic()
            self.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            return self

        def __exit__(self, *exc):
            timings[name] = {"started_at": self.started_at,
                             "seconds": round(time.monotonic() - self.start, 3)}
            return False
    return _Timer()


def _apply_script(name: str, relaxed: bool = False) -> str:
    context = " -C0" if relaxed else ""
    return f"cd /repo && {APPLY_PATCH}{context} {PATCHES_MOUNT}/{name}"


def _tail(path: Path, fallback: str) -> str:
    try:
        return _last_meaningful_line(path.read_text(encoding="utf-8", errors="replace"),
                                     fallback)
    except OSError:
        return fallback


def grade_candidate(
    *,
    instance_id: str,
    row: dict,
    image: str,
    output: Path,
    patches: list[tuple[str, bytes]],
    mode: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    gold_reference: bool = False,
    docker: Docker | None = None,
    vectors_dir: Path = VECTORS_DIR,
    drivers_dir: Path = DRIVERS_DIR,
    deps_dir: Path = DEPS_DIR,
    registry: dict | None = None,
    profile: Profile | None = None,
) -> dict:
    """Grade `patches` (applied in order) on the full scope; write report.json.

    Raises ConfigError before any container starts when the inputs are wrong.
    Every other failure is recorded in the report.
    """
    docker = docker or Docker()
    profile = profile or PROFILES.get(instance_id)
    if profile is None:
        raise ConfigError(f"no full-scope profile for {instance_id!r}")
    if row.get("repo") != profile.repo:
        raise ConfigError(f"{instance_id}: manifest repo {row.get('repo')!r} "
                          f"differs from profile repo {profile.repo!r}")
    base_commit = row.get("base_commit") or ""
    if not base_commit:
        raise ConfigError(f"{instance_id}: manifest row has no base_commit")
    contract = interface_contract(row)

    injections, overrides = profile_injections(profile)
    plans = plan_sets(profile, overrides, registry)
    loaded = {}
    for plan in plans:
        try:
            vector_set = vectors_mod.load(plan.algorithm, vectors_dir)
        except SystemExit as exc:
            raise ConfigError(str(exc)) from None
        if vector_set.case_count != PUBLISHED_CASES[plan.algorithm]:
            raise ConfigError(f"{plan.algorithm}: {vector_set.case_count} published cases, "
                              f"profile declares {PUBLISHED_CASES[plan.algorithm]}")
        loaded[plan.algorithm] = vector_set

    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ConfigError(f"output directory is not empty: {output}")
    inputs = output / "input"
    logs = output / "logs"
    responses = output / "responses"
    for directory in (inputs / "patches", inputs / "vectors", logs, responses):
        directory.mkdir(parents=True, exist_ok=True)

    injected = stage_drivers(injections, inputs / "drivers", drivers_dir)
    have_deps = deps_dir is not None and deps_dir.is_dir() and any(deps_dir.iterdir())
    needs_deps = sorted({plan.driver.source for plan in plans
                         if DEPS_MOUNT in (inputs / "drivers" / plan.driver.source)
                         .read_text(encoding="utf-8", errors="ignore")})
    if needs_deps and not have_deps:
        # Otherwise the driver exits non-zero and a missing download would be
        # scored as the candidate's BUILD_ERROR.
        raise ConfigError(f"{instance_id}: {', '.join(needs_deps)} need vendored "
                          f"crates at {deps_dir}; run python3 fetch_acvp_deps.py first")
    for algorithm, vector_set in loaded.items():
        target = inputs / "vectors" / algorithm
        target.mkdir(parents=True)
        shutil.copyfile(vector_set.directory / vectors_mod.PROMPT_FILE,
                        target / vectors_mod.PROMPT_FILE)
    patch_records = []
    for index, (label, data) in enumerate(patches):
        name = f"{index:02d}-{label}.patch"
        (inputs / "patches" / name).write_bytes(data)
        patch_records.append({"label": label, "file": f"input/patches/{name}",
                              "sha256": _sha256(data), "bytes": len(data),
                              "applied": False, "context_relaxed": False})

    results = {plan.algorithm: SetResult(
        plan.algorithm, loaded[plan.algorithm].case_count,
        vectors_commit=vectors_mod.commit_for(plan.algorithm, vectors_dir)) for plan in plans}
    # Only the frozen gold patch may use a driver's registered context-free
    # retry (Driver.relax_gold_patch_context); a candidate is applied strictly.
    allow_relaxed_first_patch = gold_reference and any(
        plan.registered.relax_gold_patch_context for plan in plans)
    timings: dict = {}
    run_detail = ""
    observed_head = ""
    name = f"pqcbench-acvp-cand-{uuid.uuid4().hex[:12]}"
    # Read-only: staged drivers, prompt-only vectors, the patches, vendored deps.
    # Responses come back on the exec's stdout, so nothing in the container can
    # write to the host.
    mounts = [(inputs / "drivers", DRIVERS_MOUNT), (inputs / "vectors", VECTORS_MOUNT),
              (inputs / "patches", PATCHES_MOUNT)]
    if have_deps:
        mounts.append((deps_dir, DEPS_MOUNT))

    def mark(states_from: int, state: str, detail: str, stage: str = "") -> None:
        for plan in plans[states_from:]:
            result = results[plan.algorithm]
            result.state, result.detail = state, detail
            result.failed_stage = result.failed_stage or stage

    deadline = _Deadline(timeout)
    started = time.monotonic()
    current = 0
    try:
        with _stage(timings, "container_start"):
            try:
                proc = docker.start(name, image, mounts, timeout=min(300, deadline.remaining()))
            except FileNotFoundError:
                proc = subprocess.CompletedProcess([], 127, "", "docker not found on PATH")
        if proc.returncode != 0:
            raise _Harness(f"container did not start: "
                           f"{(proc.stderr or proc.stdout or '').strip()[:300]}")

        setup_log = logs / "setup.log"
        with setup_log.open("w") as log, _stage(timings, "base_check"):
            head_file = logs / "base-head.txt"
            with head_file.open("w") as head:
                code = docker.exec(name, "git -C /repo rev-parse HEAD", head, log,
                                   deadline.remaining())
            observed_head = head_file.read_text().strip()
        if code != 0 or observed_head != base_commit:
            raise _Harness(f"container HEAD {observed_head or '(unavailable)'} is not "
                           f"base_commit {base_commit}")

        with setup_log.open("a") as log, _stage(timings, "apply"):
            for index, record in enumerate(patch_records):
                if record["bytes"] == 0 or not patches[index][1].strip():
                    record["skipped_empty"] = True
                    continue
                patch_name = Path(record["file"]).name
                log.write(f"$ git apply {patch_name}\n")
                log.flush()
                code = docker.exec(name, _apply_script(patch_name), log, log,
                                   deadline.remaining())
                if code != 0 and index == 0 and allow_relaxed_first_patch:
                    log.write(f"$ git apply -C0 {patch_name}  # registered gold-patch "
                              "compatibility retry\n")
                    log.flush()
                    code = docker.exec(name, _apply_script(patch_name, relaxed=True),
                                       log, log, deadline.remaining())
                    record["context_relaxed"] = code == 0
                if code != 0:
                    raise _Scored(SETUP_ERROR, "apply",
                                  f"{record['label']} patch does not apply: "
                                  + _tail(setup_log, f"git apply exited {code}"))
                record["applied"] = True

        for current, plan in enumerate(plans):
            run_set(docker, name, plan, results[plan.algorithm], loaded[plan.algorithm],
                    logs, responses, deadline)
        current = len(plans)
    except _Harness as exc:
        mark(current, HARNESS_ERROR, str(exc), "setup")
        run_detail = str(exc)
    except _Scored as exc:
        mark(current, exc.state, exc.detail, exc.stage)
        run_detail = exc.detail
    except subprocess.TimeoutExpired:
        run_detail = f"instance deadline of {timeout:g}s exceeded"
        mark(current, TIMEOUT, run_detail, "deadline")
    finally:
        docker.remove(name)
        timings["total"] = {"seconds": round(time.monotonic() - started, 3)}

    report = build_report(
        instance_id=instance_id, profile=profile, plans=plans, results=results,
        mode=mode, image=image, image_id=docker.image_id(image), base_commit=base_commit,
        observed_head=observed_head, contract=contract, patches=patch_records,
        injected=injected, timings=timings, container=name, detail=run_detail)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


class _Harness(Exception):
    pass


class _Scored(Exception):
    def __init__(self, state: str, stage: str, detail: str) -> None:
        super().__init__(detail)
        self.state, self.stage, self.detail = state, stage, detail


def run_set(docker: Docker, name: str, plan: SetPlan, result: SetResult, vector_set,
            logs: Path, responses: Path, deadline: _Deadline) -> None:
    """Install, build and run one vector set's driver; grade its response.

    Raises subprocess.TimeoutExpired when the instance deadline passes.
    """
    driver = plan.driver
    algorithm = plan.algorithm
    build_log = logs / f"{algorithm}.build.log"
    driver_log = logs / f"{algorithm}.driver.log"
    response_path = responses / f"{algorithm}.json"
    result.logs = {"build": f"logs/{build_log.name}", "driver": f"logs/{driver_log.name}",
                   "response": f"responses/{response_path.name}"}
    stage = "install"
    try:
        with build_log.open("w") as log:
            with _stage(result.timings, stage):
                code = docker.exec(
                    name, f"mkdir -p $(dirname {driver.dest}) && "
                          f"cp {DRIVERS_MOUNT}/{driver.source} {driver.dest}",
                    log, log, deadline.remaining())
            if code != 0:
                result.state, result.failed_stage = HARNESS_ERROR, stage
                result.detail = _tail(build_log, f"driver install exited {code}")
                return
            if driver.build:
                stage = "build"
                with _stage(result.timings, stage):
                    code = docker.exec(name, f"cd /repo && {driver.build}", log, log,
                                       deadline.remaining())
                if code != 0:
                    result.state, result.failed_stage = BUILD_ERROR, stage
                    result.detail = _tail(build_log, f"driver build exited {code}")
                    return
        stage = "driver_run"
        prompt = f"{VECTORS_MOUNT}/{algorithm}/{vectors_mod.PROMPT_FILE}"
        run = driver.run.replace(drivers_mod.PROMPT_PLACEHOLDER, prompt)
        with response_path.open("w") as out, driver_log.open("w") as err, \
                _stage(result.timings, stage):
            code = docker.exec(name, f"cd /repo && {run}", out, err, deadline.remaining())
    except subprocess.TimeoutExpired:
        result.failed_stage = stage
        raise
    if code != 0:
        # Most drivers compile the candidate inside their run script (cargo,
        # make, go test, fpc), so a non-zero run is a build or runtime failure
        # of the candidate, never a verdict-free harness fault.
        result.state, result.failed_stage = BUILD_ERROR, "driver_run"
        result.detail = _tail(driver_log, f"driver exited {code}")
        return
    graded = grade_response(response_path.read_text(encoding="utf-8", errors="replace"),
                            vector_set)
    result.state, result.detail = graded["state"], graded["detail"]
    if graded["state"] == HARNESS_ERROR:
        result.failed_stage = "grade"
    result.results = graded.get("results", [])


def build_report(*, instance_id, profile, plans, results, mode, image, image_id,
                 base_commit, observed_head, contract, patches, injected, timings,
                 container, detail) -> dict:
    sets = [results[plan.algorithm].to_dict(plan) for plan in plans]
    totals = {key: sum(s[key] for s in sets)
              for key in ("published", "graded", "passed", "failed", "excluded",
                          "not_run", "errored", "unanswered")}
    if any(s["state"] == HARNESS_ERROR for s in sets):
        status = HARNESS_ERROR
    elif totals["passed"] == totals["published"]:
        status = PASSED
    else:
        status = FAILED
    states: dict[str, int] = {}
    for s in sets:
        states[s["state"]] = states.get(s["state"], 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "acvp-candidate-full-scope",
        "instance_id": instance_id,
        "mode": mode,
        "status": status,
        "scored": status != HARNESS_ERROR,
        "resolved": status == PASSED,
        "detail": detail,
        "passed_total": totals["passed"],
        "graded_total": totals["graded"],
        "published_total": totals["published"],
        "failed_total": totals["failed"],
        "not_run_total": totals["not_run"],
        "errored_total": totals["errored"],
        "excluded_total": totals["excluded"],
        "unanswered_total": totals["unanswered"],
        "expected_published_total": profile.published_cases,
        "set_states": states,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "image": image,
        "image_id": image_id,
        "container": container,
        "network": "none",
        "base_commit": base_commit,
        "observed_head": observed_head,
        "test_patch_applied": False,
        "interface_contract": contract,
        "patches": patches,
        "vectors_commit": VECTORS_COMMIT,
        "full_scope_profile": {
            "repo": profile.repo,
            "algorithms": list(profile.algorithms),
            "registered_cases": profile.registered_cases,
            "frozen_runner": profile.runner,
            "frozen_runner_sha256": _sha256((EXPERIMENTS_DIR / profile.runner).read_bytes())
            if profile.runner else None,
            "provenance": profile.provenance,
            "evidence": profile.evidence,
            "injected_drivers": injected,
        },
        "grader_sha256": _sha256(Path(__file__).read_bytes()),
        "timings": timings,
        "vector_sets": sets,
    }


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------

def exit_code_for(report: dict) -> int:
    return {PASSED: EXIT_PASSED, FAILED: EXIT_FAILED}.get(report["status"],
                                                          EXIT_HARNESS_ERROR)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_acvp.py --candidate-full-scope",
        description="Grade one patch on the full acvp_issue ACVP scope (all "
                    "published cases of the instance's vector sets).")
    parser.add_argument("--instance-id", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--patch", type=Path,
                        help="Candidate patch applied on base_commit (an empty file "
                             "grades the unmodified base).")
    source.add_argument("--gold-plus-acvp", action="store_true",
                        help="Calibration: apply the row's `patch`, then `acvp_patch`.")
    parser.add_argument("--image", default=None,
                        help="Digest-pinned or local scrubbed image (default: the "
                             "row's pqc_bench.execution.base_image). Never pulled.")
    parser.add_argument("--output", type=Path, required=True,
                        help="New or empty directory for report.json, logs and inputs.")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS,
                        help="Seconds for the whole instance, all vector sets "
                             f"(default {DEFAULT_TIMEOUT_SECONDS}).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    return parser


def _with_newline(text: str) -> bytes:
    return (text if text.endswith("\n") else text + "\n").encode()


def gold_plus_acvp_patches(row: dict) -> list[tuple[str, bytes]]:
    """The calibration reference: gold then acvp_patch, test-first on a reviewed split.

    A reviewed split's gold patch edits files its test patch creates, so it applies
    only after the test patch; together they rebuild the upstream tree acvp_patch
    was written against.
    """
    from pqc_bench.manual_splits import reviewed_split

    gold = row.get("patch") or ""
    if not gold.strip():
        raise ConfigError(f"{row.get('instance_id')} has no gold patch")
    patches = []
    if reviewed_split(row) is not None:
        patches.append(("test", _with_newline(row["test_patch"])))
    patches.append(("gold", _with_newline(gold)))
    acvp = row.get("acvp_patch") or ""
    if acvp.strip():
        patches.append(("acvp", acvp.encode()))
    return patches


def _default_image(row: dict) -> str:
    execution = (row.get("pqc_bench") or {}).get("execution") or {}
    return execution.get("base_image") or ""


def main(argv: list[str] | None = None, docker: Docker | None = None) -> int:
    args = _parser().parse_args(argv)
    from pqc_bench.acvp.cli import load_instance  # avoid an import cycle with cli.run

    try:
        try:
            row = load_instance(args.manifest, args.instance_id)
        except SystemExit as exc:
            raise ConfigError(str(exc)) from None
        if args.gold_plus_acvp:
            patches = gold_plus_acvp_patches(row)
            mode = "gold-plus-acvp"
        else:
            if not args.patch.is_file():
                raise ConfigError(f"patch not found: {args.patch}")
            patches = [("candidate", args.patch.read_bytes())]
            mode = "candidate"
        image = args.image or _default_image(row)
        if not image:
            raise ConfigError("no --image and the manifest row has no base_image")
        report = grade_candidate(
            instance_id=args.instance_id, row=row, image=image, output=args.output,
            patches=patches, mode=mode, timeout=args.timeout,
            gold_reference=args.gold_plus_acvp, docker=docker)
    except ConfigError as exc:
        print(f"[acvp-candidate] configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR

    print(f"[acvp-candidate] {report['instance_id']} {report['mode']}: {report['status']} "
          f"{report['passed_total']}/{report['published_total']} passed "
          f"(graded {report['graded_total']}, NOT_RUN {report['not_run_total']}, "
          f"errored {report['errored_total']})")
    for vector_set in report["vector_sets"]:
        line = (f"  {vector_set['algorithm']}: {vector_set['state']} "
                f"{vector_set['passed']}/{vector_set['published']}")
        if vector_set["detail"]:
            line += f" — {vector_set['detail']}"
        print(line)
    print(f"[acvp-candidate] report → {args.output.resolve() / 'report.json'}")
    return exit_code_for(report)


def run(argv: list[str] | None = None) -> int:
    return main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
