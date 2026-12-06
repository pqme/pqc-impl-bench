"""Run individual PR cases and score R3 against the manifest's frozen targets."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

from pqc_bench.individual_cases import (
    PHASES,
    EVENT_PREFIX,
    command,
    fingerprint,
    phase_result,
    read_json,
    text_hash,
    validate_catalog,
    write_new,
)
from pqc_bench.loader import load_pr_row
from pqc_bench.jsonl import iter_jsonl
from pqc_bench.paths import BENCH
from .common import EVENT_FILE, INVENTORY


def commands(row):
    iid = row["instance_id"]
    selected = re.sub(
        r"\s*&&\s*", " && ", row["pqc_bench"]["execution"]["test_command"]
    )
    if iid.startswith("cloudflare"):
        pkg = (
            "./kem/mlkem"
            if iid.endswith("470")
            else "./sign/mldsa/..."
            if iid.endswith("480")
            else "./sign/slhdsa"
        )
        return f'GOTOOLCHAIN=auto go test -run "^$" {pkg}', selected
    if iid.startswith(("RustCrypto", "orion-rs")):
        selected = selected.replace("cargo test", "cargo test --offline")
        return selected.split(" -- ")[0] + " --no-run", selected
    if iid.startswith("openjdk"):
        return "make jdk JOBS=4", selected.replace("make test", "make test JOBS=4")
    if iid.startswith("vlang"):
        return "./v -version", selected
    if iid.startswith("randombit"):
        build, test = selected.rsplit(" && ", 1)
        return build.replace("$(nproc)", "4"), test
    if iid.startswith("openssl"):
        build, test = selected.rsplit(" && ", 1)
        return build.replace("$(nproc)", "4"), "HARNESS_VERBOSE=1 " + test.replace(
            "$(nproc)", "4"
        )
    if iid.startswith("Xor-el"):
        build, test = selected.split(" && ", 1)
        return build, test
    if iid.endswith("liboqs-1919"):
        build, test = selected.rsplit(" && ", 1)
        return build.replace("ninja -C", "ninja -j4 -C"), test
    if iid.endswith("liboqs-2175"):
        build, test = selected.split(" && ", 2)[:2], selected.split(" && ", 2)[2]
        test = (
            "pqc_failed=0; "
            + test.replace("else echo", "else pqc_failed=1; echo")
            + "\nexit $pqc_failed"
        )
        return " && ".join(build).replace("ninja -C", "ninja -j4 -C").replace(
            " >/dev/null 2>&1", ""
        ), test
    raise ValueError(f"unsupported instance {iid}")


BASE_IMAGE_LABEL = "pqcbench.base-image-id"
SCRUBBED_CHECKS = (
    # Scrubbed images must not reveal the gold fix or any other revision.
    ("gold patch absent", ["test", "!", "-e", "/tmp/fix.patch"]),
    ("no refs", ["sh", "-c", 'test -z "$(git for-each-ref)"']),
    (
        "empty reflog",
        [
            "sh",
            "-c",
            'd=$(git rev-parse --git-dir) || exit 2; '
            'out=$(git reflog show --all) || exit 3; test -z "$out" || exit 4; '
            'if [ -d "$d/logs" ]; then test -z "$(find "$d/logs" -type f -size +0c)"; fi',
        ],
    ),
    (
        "only HEAD history",
        [
            "sh",
            "-c",
            "git rev-list --all > /tmp/pqc-rev-all && git rev-list HEAD > /tmp/pqc-rev-head "
            '&& test -s /tmp/pqc-rev-head '
            '&& test "$(sha256sum < /tmp/pqc-rev-all)" = "$(sha256sum < /tmp/pqc-rev-head)"; '
            "s=$?; rm -f /tmp/pqc-rev-all /tmp/pqc-rev-head; exit $s",
        ],
    ),
)


def _git_apply_outside_repo(args: list[str], patch: str) -> bytes:
    """Run `git apply` on patch text without a surrounding repository.

    Inside a repository subdirectory Git silently ignores paths outside the
    current directory, which made the parsed path set depend on the caller's cwd.
    """
    with tempfile.TemporaryDirectory(prefix="pqc-patch-paths-") as tmp:
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(tmp).resolve().parent))
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
        return subprocess.run(
            ["git", "apply", *args, "-"],
            input=patch.encode(),
            capture_output=True,
            check=True,
            cwd=tmp,
            env=env,
        ).stdout


def _unquote_git_path(path: str) -> str:
    if not (len(path) >= 2 and path[0] == path[-1] == '"'):
        return path
    # Git C-quotes unusual paths; octal escapes encode raw UTF-8 bytes.
    raw = path[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
    return raw.encode("latin-1").decode("utf-8", "replace")


def created_paths(patch: str) -> set[str]:
    """Paths a patch creates (new files), parsed by Git's own summary."""
    if not patch.strip():
        return set()
    summary = _git_apply_outside_repo(["--summary"], patch).decode()
    created = set()
    for line in summary.splitlines():
        match = re.match(r"\s*create mode [0-7]+ (.+)$", line)
        if match:
            created.add(_unquote_git_path(match.group(1)))
    return created


def patch_paths(patch: str) -> set[str]:
    """Let Git parse quoted paths, binary entries and renames without applying."""
    if not patch.strip():
        return set()
    stdout = _git_apply_outside_repo(["--numstat", "-z"], patch)
    chunks = iter(stdout.split(b"\0"))
    paths = set()
    for chunk in chunks:
        if not chunk:
            continue
        path = chunk.split(b"\t", 2)[-1]
        if path:
            paths.add(path.decode())
        else:
            paths.update((next(chunks).decode(), next(chunks).decode()))
    return paths


def mixed_source_files(row: dict, catalog: dict) -> set[str]:
    """Catalog source files that the gold implementation patch also edits.

    A correct candidate may legitimately edit these, so they are neither
    protected nor pinned to the gold post-apply hash in candidate mode.
    """
    return set(catalog["source_files"]) & patch_paths(row.get("patch", ""))


def protected_paths(row: dict, catalog: dict) -> set[str]:
    """Files a candidate may not touch: test-patch creations and pure test files.

    Files the test patch only modifies may also hold implementation code (for
    example `ml-dsa/src/lib.rs` in RustCrypto__signatures-877), so they stay
    editable; the test patch is applied after the candidate and must still apply.
    """
    return created_paths(row["test_patch"]) | (
        set(catalog["source_files"]) - mixed_source_files(row, catalog)
    )


def validate_candidate(row: dict, catalog: dict, candidate: Path):
    from pqc_bench.manual_splits import candidate_test_patch

    # Test-patch files the gold fix also edits (reviewed shared sources) stay editable.
    _, shared = candidate_test_patch(row, catalog, candidate.read_text())
    tests_only = patch_paths(row["test_patch"]) - patch_paths(row.get("patch", ""))
    protected = (tests_only | protected_paths(row, catalog)) - shared
    changed = patch_paths(candidate.read_text())
    overlap = changed & protected
    if overlap:
        raise ValueError(
            "candidate modifies frozen PR tests/fixtures: " + ", ".join(sorted(overlap))
        )


def run(
    row,
    bundle: Path,
    output: Path,
    image: str,
    phases=PHASES,
    timeout=3600,
    candidate: Path | None = None,
    fetch_dependencies=False,
    base_image_id: str | None = None,
    inject_test_patch=False,
):
    if (
        timeout <= 0
        or not phases
        or len(set(phases)) != len(phases)
        or set(phases) - set(PHASES)
    ):
        raise ValueError("require positive timeout and distinct valid phases")
    catalog = read_json(bundle / "catalog.json")
    validate_catalog(catalog)
    patch = (bundle / "reporting.patch").read_text()
    if (
        catalog["instance_id"] != row["instance_id"]
        or catalog["base_commit"] != row["base_commit"]
        or catalog["test_patch_sha256"] != text_hash(row["test_patch"])
        or catalog["selection_command"] != row["pqc_bench"]["execution"]["test_command"]
        or catalog["adapter_patch_sha256"] != text_hash(patch)
    ):
        raise ValueError("reporting bundle differs from frozen manifest")
    if candidate and catalog.get("validation_control"):
        raise ValueError("negative controls cannot evaluate candidate patches")
    official = bool(row.get("pqc_bench", {}).get("grading")) and not catalog.get("validation_control")
    if official:
        from .grading import load_reference

        frozen_reference, frozen_catalog = load_reference(row)
        if catalog != frozen_catalog:
            raise ValueError("run catalog differs from frozen grading reference")
    if candidate:
        validate_candidate(row, catalog, candidate)
    candidate_tests = row["test_patch"]
    omitted_tests, shared = [], set()
    if candidate:
        from pqc_bench.manual_splits import candidate_test_patch

        candidate_tests, shared = candidate_test_patch(row, catalog, candidate.read_text())
        if candidate_tests != row["test_patch"]:
            omitted_tests = sorted(shared)
    from pqc_bench.manual_splits import reviewed_split

    split = reviewed_split(row)
    cargo_metadata = split.get("cargo_test_metadata", {}) if split else {}
    tests_first = bool(candidate) and bool(shared) and candidate_tests == row["test_patch"]
    if candidate and tuple(phases) != ("R3",):
        raise ValueError("candidate evaluation requires --phase R3 only")
    if candidate and fetch_dependencies:
        raise ValueError("candidate evaluation never enables networking")
    if inject_test_patch and not candidate:
        raise ValueError("test-patch injection is only for candidate evaluation")
    if base_image_id is not None and not re.fullmatch(r"sha256:[0-9a-f]{64}", base_image_id):
        raise ValueError("base image must be an immutable image ID")
    if official and base_image_id and base_image_id != frozen_reference["image_id"]:
        raise ValueError("base image differs from frozen grading reference")
    output.mkdir(parents=True, exist_ok=False)
    write_new(output / "catalog.json", catalog)
    (output / "reporting.patch").write_text(patch)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
    ).strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("image must resolve locally to an immutable image ID")
    expected_base = base_image_id or (frozen_reference["image_id"] if official else None)
    if expected_base and image_id != expected_base:
        # A derived (scrubbed) image is accepted only when it names its base.
        label = subprocess.check_output(
            [
                "docker",
                "image",
                "inspect",
                "--format",
                '{{index .Config.Labels "' + BASE_IMAGE_LABEL + '"}}',
                image_id,
            ],
            text=True,
        ).strip()
        if label != expected_base:
            raise ValueError("base image differs from frozen grading reference")
    mixed = mixed_source_files(row, catalog) if candidate else set()
    results = []
    build, test = commands(row)
    for phase in phases:
        name = "pqc-individual-" + uuid.uuid4().hex[:16]
        provenance = dict(
            image_id=image_id,
            base_commit=row["base_commit"],
            test_patch_sha256=text_hash(row["test_patch"]),
            implementation_patch_sha256=hashlib.sha256(
                candidate.read_bytes()
            ).hexdigest()
            if candidate
            else text_hash(row["patch"]),
            implementation="candidate" if candidate else "gold",
            selection_command=catalog["selection_command"],
            build_command=build,
            test_command=test,
            network="none",
            adapter_patch_sha256=text_hash(patch),
        )
        provenance["patch_source"] = "manifest"
        if candidate and cargo_metadata:
            provenance["cargo_test_metadata_sha256"] = fingerprint(cargo_metadata)
        if candidate:
            provenance["applied_test_patch_sha256"] = text_hash(candidate_tests)
            provenance["omitted_unselected_test_paths"] = omitted_tests
            provenance["patch_order"] = "test_first" if tests_first else "candidate_first"
        if base_image_id or (expected_base and image_id != expected_base):
            provenance["base_image_id"] = expected_base
        if inject_test_patch:
            provenance["test_patch_source"] = "injected"
        if mixed:
            provenance["unpinned_source_files"] = sorted(mixed)
        if catalog.get("validation_control"):
            provenance["execution"] = "negative_control"
            provenance["control"] = catalog["validation_control"]
        logs = []
        stage, code, timed_out = "setup", None, False
        event_text = ""
        build_log = test_log = ""
        timings = {}
        current = []

        def begin(name=None):
            if current:
                label, wall, mono = current.pop()
                timings[label] = dict(
                    start=wall,
                    end=_utc_now(),
                    duration_seconds=round(time.monotonic() - mono, 3),
                )
            if name:
                current.append((name, _utc_now(), time.monotonic()))

        try:
            begin("setup")
            subprocess.run(
                [
                    "docker",
                    "create",
                    "--name",
                    name,
                    "--network",
                    "bridge" if fetch_dependencies else "none",
                    "--entrypoint",
                    "sleep",
                    image_id,
                    "infinity",
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(["docker", "start", name], check=True, capture_output=True)

            def execute(*argv):
                result = command(["docker", "exec", name, *argv], timeout)
                logs.append("=== " + json.dumps(argv) + " ===\n" + result[1])
                return result

            code, head, timed_out = execute("git", "rev-parse", "HEAD")
            if code != 0 or head.strip() != row["base_commit"]:
                raise ValueError("base revision mismatch")
            # The manifest owns the split. Base images supply the unchanged checkout
            # and toolchain; their historical embedded patch copies may be older.
            # Never inject the gold implementation into a candidate container.
            inputs = {"/tmp/test.patch": row["test_patch"]}
            if not candidate:
                inputs["/tmp/fix.patch"] = row["patch"]
            with tempfile.TemporaryDirectory(prefix="pqc-manifest-patches-") as tmp:
                for target, content in inputs.items():
                    staged = Path(tmp) / Path(target).name
                    staged.write_text(content)
                    subprocess.run(
                        ["docker", "cp", str(staged), name + ":" + target],
                        check=True, capture_output=True,
                    )
            expected_hashes = {path: text_hash(content) for path, content in inputs.items()}
            code, hashes, timed_out = execute("sha256sum", *expected_hashes)
            actual = {
                line.split()[1]: line.split()[0]
                for line in hashes.splitlines()
                if len(line.split()) == 2
            }
            if actual != expected_hashes:
                raise ValueError("embedded patch mismatch")
            if inject_test_patch:
                for label, argv in SCRUBBED_CHECKS:
                    check, _, _ = execute(*argv)
                    if check != 0:
                        raise ValueError("scrubbed image check failed: " + label)
            if candidate:
                subprocess.run(
                    [
                        "docker",
                        "cp",
                        str(candidate.resolve()),
                        name + ":/tmp/pqc-candidate.patch",
                    ],
                    check=True,
                    capture_output=True,
                )
            begin("apply")
            if candidate:
                tests = "/tmp/test.patch"
                if candidate_tests != row["test_patch"]:
                    with tempfile.TemporaryDirectory(prefix="pqc-selected-tests-") as tmp:
                        selected = Path(tmp) / "test.patch"
                        selected.write_text(candidate_tests)
                        subprocess.run(
                            ["docker", "cp", str(selected), name + ":/tmp/pqc-selected-tests.patch"],
                            check=True, capture_output=True,
                        )
                    tests = "/tmp/pqc-selected-tests.patch"
                implementation = (
                    [("candidate", "/tmp/pqc-candidate.patch")]
                    if candidate.read_text().strip()
                    else []
                )
                # Candidates see only the base tree, so hidden tests come after them; exact
                # gold on a reviewed split is the test-first positive control.
                test_step = [("test_patch", tests)]
                patches = test_step + implementation if tests_first else implementation + test_step
            else:
                patches = [] if phase == "R1" else [("test_patch", "/tmp/test.patch")]
                if phase == "R3":
                    patches.append(("gold", "/tmp/fix.patch"))
            for label, path in patches:
                code, _, timed_out = execute(
                    "git", "apply", "--whitespace=nowarn", "--ignore-whitespace", path
                )
                if code != 0:
                    provenance["apply_failure"] = label
                    break
            if code == 0 and candidate and cargo_metadata and not tests_first:
                from pqc_bench.manual_splits import merge_cargo_test_metadata

                for path, metadata in cargo_metadata.items():
                    check, content, _ = execute("cat", path)
                    if check != 0:
                        raise ValueError(f"candidate Cargo manifest missing: {path}")
                    merged = merge_cargo_test_metadata(content, metadata)
                    with tempfile.TemporaryDirectory(prefix="pqc-cargo-test-metadata-") as tmp:
                        staged = Path(tmp) / "Cargo.toml"
                        staged.write_text(merged)
                        subprocess.run(
                            ["docker", "cp", str(staged), name + ":/repo/" + path],
                            check=True, capture_output=True,
                        )
                    check, digest, _ = execute("sha256sum", path)
                    if check != 0 or digest.split()[0] != text_hash(merged):
                        raise ValueError(f"Cargo test metadata merge failed: {path}")
            if code == 0 and phase != "R1":
                for path, expected in catalog["source_files"].items():
                    if path in mixed:
                        # Test hunks already applied cleanly on top of the
                        # candidate; its own edits make the gold hash moot.
                        continue
                    check, digest, _ = execute("sha256sum", path)
                    if check != 0 or digest.split()[0] != expected:
                        raise ValueError(f"frozen PR test/fixture changed: {path}")
            applied = not patch
            if code == 0 and patch:
                subprocess.run(
                    [
                        "docker",
                        "cp",
                        str((bundle / "reporting.patch").resolve()),
                        name + ":/tmp/pqc-reporting.patch",
                    ],
                    check=True,
                    capture_output=True,
                )
                # Missing PR test code on R1 is expected. Do not change it into R2.
                check, _, _ = execute(
                    "git", "apply", "--check", "/tmp/pqc-reporting.patch"
                )
                if check == 0:
                    code, _, timed_out = execute(
                        "git", "apply", "/tmp/pqc-reporting.patch"
                    )
                    applied = code == 0
                elif phase != "R1":
                    raise ValueError("reporting overlay cannot apply to PR tests")
            provenance["reporting_overlay_applied"] = applied
            if code == 0 and applied and catalog.get("random_inputs"):
                from .fixed_random import DIRECTORY, materialize

                with tempfile.TemporaryDirectory(prefix="pqc-fixed-inputs-") as tmp:
                    materialize(catalog, Path(tmp))
                    subprocess.run(
                        ["docker", "cp", tmp, name + ":" + DIRECTORY],
                        check=True,
                        capture_output=True,
                    )
                code, _, timed_out = execute(
                    "sh", "-c", f"cd {DIRECTORY} && sha256sum --quiet -c SHA256SUMS"
                )
                provenance["random_inputs"] = {
                    k: v for k, v in catalog["random_inputs"].items() if k != "streams"
                }
                provenance["random_inputs"]["manifest_sha256"] = fingerprint(
                    catalog["random_inputs"]
                )
            if code == 0 and fetch_dependencies:
                if not row["instance_id"].startswith(("RustCrypto", "orion-rs")):
                    raise ValueError(
                        "dependency fetching is only supported for Cargo adapters"
                    )
                code, _, timed_out = execute("cargo", "fetch")
                subprocess.run(
                    ["docker", "network", "disconnect", "bridge", name],
                    check=True,
                    capture_output=True,
                )
                provenance["dependency_fetch_network"] = (
                    "bridge; disconnected before build/test"
                )
                _, lock_hash, _ = execute("sha256sum", "Cargo.lock")
                provenance["cargo_lock_sha256"] = (
                    lock_hash.split()[0] if lock_hash else None
                )
            if code == 0:
                stage = "build"
                begin("build")
                code, build_log, timed_out = execute("bash", "-c", build)
            if code == 0:
                stage = "test"
                begin("test")
                code, _, timed_out = execute("sh", "-c", ": > " + EVENT_FILE)
                if code == 0:
                    code, test_log, timed_out = execute("bash", "-c", test)
                else:
                    stage = "setup"
            begin("collect")
            provenance["command_exit_code"] = code
            if catalog.get("random_inputs") and applied:
                from .fixed_random import TRACE

                subprocess.run(
                    [
                        "docker",
                        "cp",
                        name + ":" + TRACE,
                        str(output / f"{phase}.random.jsonl"),
                    ],
                    capture_output=True,
                )
                trace = output / f"{phase}.random.jsonl"
                if trace.exists():
                    domains = [
                        json.loads(line)["domain"]
                        for line in trace.read_text().splitlines()
                    ]
                    if set(domains) - set(catalog["random_inputs"]["streams"]):
                        raise ValueError("unknown random-input stream was consumed")
                    provenance["random_input_trace_sha256"] = text_hash(
                        trace.read_text()
                    )
                    provenance["random_input_streams_used"] = len(domains)
            if catalog["adapter"] == "events":
                cp = subprocess.run(
                    [
                        "docker",
                        "cp",
                        name + ":" + EVENT_FILE,
                        str(output / f"{phase}.events"),
                    ],
                    capture_output=True,
                )
                if cp.returncode == 0:
                    event_text = (output / f"{phase}.events").read_text()
                # Envelope identifies this exact inventory. Missing cases remain NOT_RUN.
                event_text = (
                    EVENT_PREFIX
                    + json.dumps(
                        dict(event="run_start", catalog_sha256=fingerprint(catalog))
                    )
                    + "\n"
                    + event_text
                )
                if not timed_out:
                    event_text += EVENT_PREFIX + '{"event":"run_end"}\n'
            begin()
            provenance["stage_timings"] = timings
            raw = "\n".join(logs) + "\n" + event_text
            (output / f"{phase}.log").write_text(raw)
            (output / f"{phase}.build.log").write_text(build_log)
            (output / f"{phase}.test.log").write_text(test_log)
            # Make/ctest may return 2 for test failures. Keep raw exit in provenance.
            normalized = (
                1 if stage == "test" and code is not None and 0 < code < 126 else code
            )
            result = phase_result(
                catalog,
                phase,
                raw,
                normalized,
                adapter=catalog["adapter"],
                stage=stage,
                timed_out=timed_out,
                provenance=provenance,
            )
            write_new(output / f"{phase}.json", result)
            from pqc_bench.individual_case_report import (
                catalog_groups,
                summarize,
                markdown,
            )

            report = summarize(
                catalog,
                result,
                raw,
                catalog_groups(catalog),
                f"{row['instance_id']} {phase} individual PR cases",
            )
            write_new(output / phase / "report.json", report)
            (output / phase / "report.md").write_text(markdown(report))
            results.append(result)
            print(
                row["instance_id"], phase, result["state"], result["counts"], flush=True
            )
        finally:
            subprocess.run(
                ["docker", "rm", "-f", name], capture_output=True, timeout=60
            )
    if set(phases) == set(PHASES):
        from .comparison import comparison

        write_new(output / "comparison.json", comparison(output))
    if official and "R3" in phases:
        from .grading import score

        write_new(output / "evaluation.json", score(row, output))
    return results


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, default=BENCH / "instances.jsonl")
    p.add_argument(
        "--bundle-root",
        type=Path,
        help="Override adapter directories; defaults to each manifest grading reference",
    )
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--instance-id", action="append")
    p.add_argument("--phase", action="append", choices=PHASES)
    p.add_argument("--timeout", type=float, default=3600)
    p.add_argument("--candidate-patch", type=Path)
    p.add_argument(
        "--fetch-dependencies",
        action="store_true",
        help="fetch Cargo dependencies before disconnecting networking",
    )
    args = p.parse_args()
    ids = args.instance_id or [row["instance_id"] for row in
                               iter_jsonl(args.manifest, resolve_artifacts=False)]
    if not ids or len(ids) != len(set(ids)):
        p.error("require nonempty, unique instance IDs")
    if args.candidate_patch and len(ids) != 1:
        p.error("candidate patch requires exactly one instance")
    for iid in ids:
        row = load_pr_row(args.manifest, iid)
        if row.get("pqc_bench", {}).get("grading"):
            from .grading import checked_path, load_reference

            reference, _ = load_reference(row)
            image = reference["image_id"]
            bundle = checked_path(BENCH, row["pqc_bench"]["grading"]["adapter"])
        else:
            # Historical experiments without frozen grading retain their inventory.
            inventory = json.loads(INVENTORY.read_text())["instances"]
            image = next(x["image_id"] for x in inventory if x["instance_id"] == iid)
            bundle = BENCH / "experiments/individual_cases/adapters" / iid
        run(
            row,
            args.bundle_root / iid if args.bundle_root else bundle,
            args.output / iid,
            image,
            args.phase or PHASES,
            args.timeout,
            args.candidate_patch,
            args.fetch_dependencies and iid.startswith(("RustCrypto", "orion-rs")),
        )


if __name__ == "__main__":
    main()
