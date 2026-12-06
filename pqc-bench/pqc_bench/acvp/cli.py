"""Validate an instance against NIST ACVP vectors, independently of its tests.

This is the second oracle. `run_instance.py` reports whether the repository's
own tests flipped; this reports whether the implementation computes FIPS
203/204/205 correctly. Neither reads the other's inputs, so a disagreement
between them is a real finding rather than a bookkeeping artefact.

    # validate the gold patch (calibration: a correct driver scores 100%)
    python3 run_acvp.py --instance-id cloudflare__circl-470 --gold

    # validate the base commit (expect NOT_RUN: nothing implemented yet)
    python3 run_acvp.py --instance-id cloudflare__circl-470

    # grade a model-generated patch
    python3 run_acvp.py --instance-id cloudflare__circl-470 \
        --patch predictions/circl-470.patch --require-strong-interface

Exit codes, so this can gate CI without parsing the JSON:

    0  fully conformant
    1  conformance failures (the implementation computed wrong answers)
    2  not gradeable (NOT_RUN - the algorithm was not reachable)
    3  harness error (docker missing, timeout, unusable driver output)
    4  configuration error (no driver, unknown instance, vectors changed)

1 is reserved strictly for real conformance failures. Setup problems get their
own code so a CI job cannot mistake a stale vector file for a broken patch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from pqc_bench.artifacts import resolve_row

from pqc_bench.acvp import drivers as drivers_mod
from pqc_bench.acvp import eligibility
from pqc_bench.acvp import service, store
from pqc_bench.acvp.outcomes import ConformanceReport, RunStatus
from pqc_bench.docker_runner import image_tag

# pqc_bench/acvp/cli.py -> pqc-bench/, where the manifest and recipes live.
from pqc_bench.paths import BENCH as BENCH_ROOT
DEFAULT_MANIFEST = BENCH_ROOT / "instances.direct_pqc.implementations.nist_standard.jsonl"

EXIT_CONFORMANT = 0
EXIT_NONCONFORMANT = 1
EXIT_NOT_GRADEABLE = 2
EXIT_HARNESS_ERROR = 3
EXIT_CONFIG_ERROR = 4


class _Parser(argparse.ArgumentParser):
    """ArgumentParser whose usage errors use the config-error exit code.

    argparse exits 2 by default, which this CLI reserves for NOT_RUN. Raising a
    string-payload SystemExit routes usage errors through the same handler as
    every other setup problem, keeping each exit code unambiguous.
    """

    def error(self, message: str):  # noqa: D102 - argparse override
        self.print_usage(sys.stderr)
        raise SystemExit(f"{self.prog}: error: {message}")


def run_identity(gold: bool, patch: Path | None, label: str | None) -> str:
    """Name this run so its result cannot overwrite a different one.

    An explicit --run-label wins (use a model name when grading predictions).
    Otherwise: "gold" for the frozen patch, "base" for no patch, and
    "patch-<digest>" for anything else, so two different model patches for the
    same instance land in two different files.
    """
    if label:
        return re.sub(r"[^A-Za-z0-9._-]", "-", label)
    if gold:
        return "gold"
    if patch is None:
        return "base"
    if not patch.is_file():
        # Reached before service.validate's own existence check, so without
        # this the hash below raised FileNotFoundError and exited 1 - the code
        # reserved for genuine conformance failures.
        raise SystemExit(f"patch not found: {patch}")
    digest = hashlib.sha256(patch.read_bytes()).hexdigest()[:12]
    return f"patch-{digest}"


def load_instance(manifest: Path, instance_id: str) -> dict:
    if not manifest.exists():
        raise SystemExit(f"Manifest not found: {manifest}. Pass --manifest.")
    with manifest.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("instance_id") == instance_id:
                return resolve_row(row, manifest)
    raise SystemExit(f"instance_id {instance_id!r} not found in {manifest}")


def write_gold_patch(row: dict, destination: Path) -> Path:
    """Materialise the instance's frozen implementation patch for --gold."""
    patch = row.get("patch") or ""
    if not patch.strip():
        raise SystemExit(f"{row['instance_id']} has no implementation patch to apply")
    if not patch.endswith("\n"):
        patch += "\n"  # git apply rejects patches without a trailing newline
    destination.write_text(patch, encoding="utf-8")
    return destination


def exit_code_for(report: ConformanceReport) -> int:
    if report.status is RunStatus.ERROR:
        return EXIT_HARNESS_ERROR
    if report.status is RunStatus.NOT_RUN:
        return EXIT_NOT_GRADEABLE
    return EXIT_CONFORMANT if report.failed == 0 else EXIT_NONCONFORMANT


def describe(report: ConformanceReport) -> str:
    """One-line summary that cannot be mistaken for full conformance.

    When a driver claims only part of a vector set, "100% conformant" would
    imply the whole ACVP mode passed. The excluded cases are named on the same
    line as the score, so the limit travels with the number rather than living
    only in the JSON.
    """
    if report.status is not RunStatus.COMPLETED:
        return f"{report.status.value}: {report.detail}"

    rate = report.conformance_rate
    if report.full_scope:
        line = f"{report.passed}/{report.total} cases passed — {rate:.1f}% conformant"
    else:
        line = (
            f"{report.passed}/{report.total} claimed-scope cases passed "
            f"— {rate:.1f}% of claimed scope; "
            f"{report.excluded_cases}/{report.published_cases} published cases "
            f"excluded. NOT full {report.algorithm} conformance."
        )
        if report.scope_filter:
            covered = "; ".join(
                # Values are whatever the vector set uses: sigGen scopes on a
                # boolean `deterministic`, not only on strings.
                f"{attribute}={'/'.join(str(v) for v in values)}"
                for attribute, values in sorted(report.scope_filter.items())
            )
            line += f"\n  covered: {covered}"
        if report.excluded_note:
            # The full rationale lives in the report; the terminal gets enough
            # to know what was left out and why to go read it.
            note = " ".join(report.excluded_note.split())
            if len(note) > 140:
                note = note[:137].rsplit(" ", 1)[0] + "… (full note in the report)"
            line += f"\n  excluded: {note}"
    if report.failures:
        shown = ", ".join(f"tg{c.tg_id}/tc{c.tc_id}" for c in report.failures[:5])
        line += f"\n  first failures: {shown}"
    if report.pairing_forced:
        # The eligibility check was overridden, so this score may describe code
        # unrelated to the instance. Say so on the same line as the number.
        line = (
            "FORCED PAIRING — this vector set does not match the instance; "
            "the score below may measure unrelated code.\n" + line
        )
    return line


def main() -> int:
    parser = _Parser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--instance-id", required=True,
                        help="Instance to validate, e.g. cloudflare__circl-470.")
    parser.add_argument("--algorithm", default=None,
                        help="Vector set to run. Defaults to the instance's only "
                             "registered driver; required when a repo has several.")
    parser.add_argument("--patch", type=Path, default=None,
                        help="Implementation patch to apply before validating.")
    parser.add_argument("--gold", action="store_true",
                        help="Apply the instance's own frozen patch. Use this to "
                             "calibrate a new driver: it must score 100%%.")
    parser.add_argument("--image", default=None,
                        help=f"Docker image (default: {image_tag('<instance-id>')}).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST,
                        help="Benchmark JSONL holding the instance row.")
    parser.add_argument("--require-strong-interface", action="store_true",
                        help="Refuse drivers that name symbols the gold patch "
                             "introduces. Set this whenever grading a patch you "
                             "did not write.")
    parser.add_argument("--force-mismatch", action="store_true",
                        help="Run even when the vector set does not match the "
                             "instance's algorithm family or specification "
                             "revision. Recorded in the report. Use only for a "
                             "deliberate repo-wide sweep.")
    parser.add_argument("--run-label", default=None,
                        help="Name for this run, used in the result path and as "
                             "part of the aggregate key. Use a model name when "
                             "grading predictions. Default: gold / base / "
                             "patch-<digest>.")
    parser.add_argument("--results-dir", type=Path, default=store.DEFAULT_RESULTS_DIR,
                        help=f"Where per-run reports are written "
                             f"(default: {store.DEFAULT_RESULTS_DIR}).")
    parser.add_argument("--out", type=Path, default=None,
                        help="Aggregate JSONL to upsert this result into, keyed by "
                             "(instance_id, algorithm). Defaults to "
                             f"<results-dir>/{store.AGGREGATE_NAME}; pass --no-aggregate "
                             "to skip it.")
    parser.add_argument("--no-aggregate", action="store_true",
                        help="Write only the per-run report, not the aggregate.")
    parser.add_argument("--timeout", type=int, default=service.DEFAULT_TIMEOUT_SECONDS,
                        help="Seconds allowed for the driver.")
    parser.add_argument("--no-verify-digests", action="store_true",
                        help="Skip vector digest checks. Local experiments only; "
                             "results are not comparable.")
    args = parser.parse_args()

    if args.patch and args.gold:
        parser.error("--patch and --gold are mutually exclusive")
    if args.patch and not args.patch.is_file():
        parser.error(f"--patch file not found: {args.patch}")

    row = load_instance(args.manifest, args.instance_id)
    repo = row["repo"]

    available = drivers_mod.for_repo(repo)
    if not available:
        raise SystemExit(
            f"No ACVP driver for {repo!r}. Add acvp/drivers/{repo}.toml — "
            "see acvp/README.md for the contract."
        )
    if args.algorithm:
        driver = drivers_mod.get_driver(repo, args.algorithm)
    elif len(available) == 1:
        driver = available[0]
    else:
        names = ", ".join(d.algorithm for d in available)
        raise SystemExit(f"{repo} has several drivers; pass --algorithm one of: {names}")

    # Refuse a meaningless pairing before any Docker work. Without this, a
    # driver matched by repo alone can grade unrelated code that happens to
    # exist in the repository and report a confident, plausible score.
    verdict = eligibility.check(row, driver.algorithm)
    if not verdict.ok:
        if not args.force_mismatch:
            raise SystemExit(
                f"refusing to run: {verdict.reason}\n"
                "Pass --force-mismatch only if you know why this pairing is "
                "meaningful; it will be recorded in the report."
            )
        print(f"[acvp] WARNING: forced mismatched pairing — {verdict.reason}")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="acvp-cli-") as tmp:
        patch = args.patch
        if args.gold:
            patch = write_gold_patch(row, Path(tmp) / "gold.patch")

        run_id = run_identity(args.gold, patch, args.run_label)
        try:
            report = service.validate(
                instance_id=args.instance_id,
                repo=repo,
                image=args.image or image_tag(args.instance_id),
                driver=driver,
                patch=patch,
                relax_patch_context=(
                    args.gold and driver.relax_gold_patch_context
                ),
                require_strong_interface=args.require_strong_interface,
                timeout=args.timeout,
                verify_digests=not args.no_verify_digests,
                run_id=run_id,
            )
        except SystemExit as exc:
            # Missing or drifted vectors, absent driver source: the run never
            # started, so this is not a verdict on the implementation.
            print(exc, file=sys.stderr)
            return EXIT_CONFIG_ERROR

    report.pairing_forced = not verdict.ok
    print(describe(report))

    # Always persist the run, the way run_instance.py always writes report.json.
    # A result that exists only in a terminal scrollback cannot be audited.
    written = store.write_run_report(report, args.results_dir)
    print(f"[acvp] report → {written}")

    if not args.no_aggregate:
        aggregate = args.out or (args.results_dir / store.AGGREGATE_NAME)
        store.upsert_aggregate(report, aggregate, args.results_dir)
        print(f"[acvp] aggregate → {aggregate}")

    return exit_code_for(report)


def run() -> int:
    """Entry point used by run_acvp.py, mapping setup failures to their code."""
    if "--candidate-full-scope" in sys.argv[1:]:
        from pqc_bench.acvp import candidate

        return candidate.main([a for a in sys.argv[1:] if a != "--candidate-full-scope"])
    try:
        return main()
    except SystemExit as exc:
        # A message payload means setup failed before any grading happened:
        # unknown instance, missing driver, drifted vectors, bad usage. An
        # integer payload is a code main() already chose.
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            return EXIT_CONFIG_ERROR
        raise
