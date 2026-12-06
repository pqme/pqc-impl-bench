"""``pqcbench`` command line. Each command is a thin wrapper over library functions."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv

from pqcbench.config import RetrievalConfig, Setting, SpecAccess, TaskDetail, expand_experiment
from pqcbench.dataset.importer import DatasetImportError, import_dataset
from pqcbench.dataset.issues import task_for
from pqcbench.dataset.loader import DatasetError, load_instances
from pqcbench.dataset.overrides import load_overrides
from pqcbench.dataset.specs import SpecCatalog, SpecMissingError, import_specs, load_spec_map
from pqcbench.grading.acvp import AcvpGrader
from pqcbench.grading.pr_cases import (
    Evaluator,
    EvaluatorError,
    ensure_image,
    grade_patches,
    read_evaluation,
    reference_image_id,
    summarize,
)
from pqcbench.grading.verdict import Verdict, classify
from pqcbench.images.tags import parse_pinned_ref
from pqcbench.io_atomic import canonical_json, read_jsonl, sha256_text, write_json
from pqcbench.orchestrate.layout import Phase, matching_runs
from pqcbench.orchestrate.pipeline import RunItem, run_pipeline
from pqcbench.orchestrate.resume import FingerprintMismatch
from pqcbench.orchestrate.stages import DockerStages
from pqcbench.parsers import PARSERS
from pqcbench.paths import HARNESS_ROOT, REPO_ROOT, default_layout
from pqcbench.prompts.render import render_system_prompt, render_task_prompt, templates_sha256
from pqcbench.report.viewer import build_viewer

# Secrets such as OPENROUTER_API_KEY come from the repository's .env (git-ignored); a value
# already set in the environment wins. They reach only the gateway container, never a task.
load_dotenv(REPO_ROOT / ".env", override=False)

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)
data_app = typer.Typer(no_args_is_help=True, help="Import, inspect and validate benchmark data.")
specs_app = typer.Typer(no_args_is_help=True, help="Manage specification documents.")
app.add_typer(data_app, name="data")
app.add_typer(specs_app, name="specs")
gate_app = typer.Typer(no_args_is_help=True, help="Checks that must pass before results count.")
app.add_typer(gate_app, name="gate")


@data_app.command("import")
def data_import(
    source: Annotated[
        Path | None, typer.Option(help="Dataset JSONL (default pqc-bench/instances.jsonl).")
    ] = None,
) -> None:
    """Split the dataset JSONL into data/instances/<id>/ (metadata + patch files)."""
    layout = default_layout()
    try:
        ids = import_dataset(source or layout.source_jsonl, layout.instances_dir)
    except (DatasetImportError, OSError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"imported {len(ids)} instances into {layout.instances_dir}")


def _grading_problem(
    root: Path, reference_rel: str, adapter_rel: str, expected_sha: str
) -> str | None:
    """Check one instance's grading reference (sha256) and adapter exist under ``root``."""
    reference = root / reference_rel
    if not reference.is_file():
        return f"missing {reference} (set PQCBENCH_GRADING_ROOT)"
    # The pqc-bench fingerprint: sha256 of the parsed JSON in canonical form (sorted keys,
    # compact separators, UTF-8), not of the file bytes.
    try:
        actual = sha256_text(canonical_json(json.loads(reference.read_text(encoding="utf-8"))))
    except json.JSONDecodeError:
        return f"unparsable {reference}"
    if actual != expected_sha:
        return f"sha256 mismatch for {reference}"
    if not (root / adapter_rel).is_dir():
        return f"missing adapter {root / adapter_rel}"
    return None


@data_app.command("validate")
def data_validate() -> None:
    """Check instances, both task texts, images, parsers, spec mapping and grading inputs."""
    layout = default_layout()
    try:
        instances = load_instances(layout.instances_dir)
    except DatasetError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    overrides = load_overrides(layout.overrides_file)
    spec_map = load_spec_map(layout.spec_map_file)
    catalog = SpecCatalog.load(layout.specs_root)
    ids = {i.instance_id for i in instances}

    errors: list[str] = []
    grading_blocked: list[str] = []
    for unknown in sorted((set(overrides) | set(spec_map)) - ids):
        errors.append(f"configuration names unknown instance {unknown}")
    for instance in instances:
        iid = instance.instance_id
        if instance.execution.parser not in PARSERS:
            errors.append(f"{iid}: no parser for {instance.execution.parser!r}")
        try:
            if not instance.execution.base_image.startswith("sha256:"):
                parse_pinned_ref(instance.execution.base_image)
        except ValueError as exc:
            errors.append(f"{iid}: {exc}")
        if iid not in spec_map:
            errors.append(f"{iid}: no entry in {layout.spec_map_file.name}")
        else:
            try:
                catalog.resolve(spec_map[iid])
            except SpecMissingError as exc:
                errors.append(f"{iid}: {exc}")
        problem = _grading_problem(
            layout.grading_root,
            instance.grading.reference,
            instance.grading.adapter,
            instance.grading.reference_sha256,
        )
        if problem:
            grading_blocked.append(f"{iid}: {problem}")

    targets = sum(len(i.fail_to_pass) + len(i.pass_to_pass) for i in instances)
    modes = Counter(i.grading.mode for i in instances)
    with_acvp_patch = sum(i.has_acvp_patch for i in instances)
    typer.echo(f"instances: {len(instances)}   grading targets: {targets}   modes: {dict(modes)}")
    typer.echo(f"acvp_patch non-empty: {with_acvp_patch}/{len(instances)}")
    for line in grading_blocked:
        typer.echo(f"GRADING  {line}")
    for line in errors:
        typer.echo(f"ERROR    {line}", err=True)
    typer.echo(f"errors: {len(errors)}   instances without grading inputs: {len(grading_blocked)}")
    raise typer.Exit(code=1 if errors else 0)


@data_app.command("viewer")
def data_viewer(
    out: Annotated[
        Path | None, typer.Option(help="Output HTML (default data/viewer.html).")
    ] = None,
) -> None:
    """Write a self-contained HTML page for browsing the imported dataset."""
    layout = default_layout()
    target = out or layout.data_root / "viewer.html"
    try:
        count = build_viewer(layout.instances_dir, load_spec_map(layout.spec_map_file), target)
    except DatasetError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"wrote {count} instances to {target} ({target.stat().st_size / 1e6:.1f} MB)")


@app.command("show-prompt")
def show_prompt(
    instance_id: str,
    setting: Annotated[Setting, typer.Option()] = Setting.CORRECTNESS,
    spec_access: Annotated[SpecAccess, typer.Option()] = SpecAccess.RAG,
    task_detail: Annotated[TaskDetail, typer.Option()] = TaskDetail.FULL,
    part: Annotated[
        str, typer.Option(help="Which prompt to print: system, task or both.")
    ] = "both",
) -> None:
    """Print the exact prompts an agent would receive (for audit)."""
    if part not in ("system", "task", "both"):
        typer.echo("error: --part must be system, task or both", err=True)
        raise typer.Exit(code=2)
    layout = default_layout()
    try:
        [instance] = load_instances(layout.instances_dir, only=[instance_id])
        names = load_spec_map(layout.spec_map_file).get(instance_id, ())
        docs = SpecCatalog.load(layout.specs_root).resolve(names)
    except (DatasetError, SpecMissingError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    templates = layout.templates_root / "prompts"
    system = render_system_prompt(
        templates, setting=setting, spec_access=spec_access, retrieval=RetrievalConfig(),
        task_detail=task_detail,
    )  # fmt: skip
    task = render_task_prompt(
        templates,
        setting=setting,
        instance=instance,
        task=task_for(instance, setting),
        spec_docs=docs,
        spec_access=spec_access,
        task_detail=task_detail,
    )
    if part in ("system", "both"):
        if part == "both":
            typer.echo("===== SYSTEM PROMPT (added to the agent framework's own) =====\n")
        typer.echo(system.text)
    if part in ("task", "both"):
        if part == "both":
            typer.echo("\n===== TASK PROMPT (first user message) =====\n")
        typer.echo(task.text)
    typer.echo(
        f"\n<!-- system {system.sha256[:12]}  task {task.sha256[:12]}  "
        f"templates {task.template_sha256[:12]} -->",
        err=True,
    )


@specs_app.command("import")
def specs_import(
    pdf_dir: Annotated[list[Path], typer.Option(help="Directories with spec PDFs.")] = [],  # noqa: B006
    markdown_dir: Annotated[
        list[Path], typer.Option(help="Directories with <stem>.md conversions.")
    ] = [],  # noqa: B006
) -> None:
    """Copy the finalized FIPS documents into harness/specs and write specs.lock.json."""
    default_src = REPO_ROOT / "replication" / "specs"
    pdf_dirs = pdf_dir or [default_src / "pdf"]
    md_dirs = markdown_dir or [default_src / "markdown"]
    try:
        entries = import_specs(pdf_dirs, md_dirs, default_layout().specs_root)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    for name, entry in entries.items():
        md = "with markdown" if "markdown" in entry else "no markdown"
        typer.echo(f"{name}  {entry['pdf_sha256'][:12]}  {md}")


def _evaluator(timeout_s: float) -> Evaluator:
    layout = default_layout()
    return Evaluator(root=layout.grading_root, manifest=layout.source_jsonl, timeout_s=timeout_s)


@app.command("grade-predictions")
def grade_predictions(
    predictions: Annotated[Path, typer.Option(help="JSONL with instance_id and model_patch.")],
    output: Annotated[Path, typer.Option(help="New directory for grades.")],
    timeout_s: Annotated[float, typer.Option(help="Per-instance evaluator timeout.")] = 3600,
) -> None:
    """Grade a predictions JSONL (correctness setting) outside the run layout. Needs Docker."""
    rows = read_jsonl(predictions)
    patches: dict[str, str | None] = {}
    for row in rows:
        iid = row["instance_id"]
        if iid in patches:
            typer.echo(f"error: duplicate prediction for {iid}", err=True)
            raise typer.Exit(code=2)
        patch = row.get("model_patch")
        patches[iid] = patch if isinstance(patch, str) else None
    if output.exists():
        typer.echo(f"error: {output} exists; grades are never overwritten", err=True)
        raise typer.Exit(code=2)
    layout = default_layout()
    instances = {i.instance_id: i for i in load_instances(layout.instances_dir)}
    unknown = sorted(set(patches) - set(instances))
    if unknown:
        typer.echo(f"error: predictions for unknown instances: {unknown}", err=True)
        raise typer.Exit(code=2)
    output.mkdir(parents=True)
    try:
        for iid, patch in sorted(patches.items()):
            if patch and patch.strip():
                instance = instances[iid]
                expected = reference_image_id(layout.grading_root, instance.grading.reference)
                ensure_image(instance.execution.base_image, expected)
        results = grade_patches(_evaluator(timeout_s), patches, output / "evaluator")
    except EvaluatorError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    records = []
    for iid, (outcome, report) in sorted(results.items()):
        records.append(
            {
                "instance_id": iid,
                "verdict": outcome.verdict.value,
                "resolved": outcome.resolved,
                "f2p_passed": outcome.f2p.passed,
                "f2p_total": outcome.f2p.total,
                "p2p_passed": outcome.p2p.passed,
                "p2p_total": outcome.p2p.total,
                "state": outcome.state,
                "detail": outcome.detail,
                "evaluation_sha256": sha256_text(canonical_json(report)) if report else None,
            }
        )
        typer.echo(
            f"{iid:34} {outcome.verdict.value:18} f2p {outcome.f2p.passed}/{outcome.f2p.total}"
        )
    write_json(output / "results.json", records)
    summary = summarize(outcome for outcome, _ in results.values())
    write_json(output / "summary.json", summary)
    typer.echo(f"resolved {summary['resolved']}/{summary['scored']} scored")


def _split(values: list[str] | None) -> list[str]:
    return [v.strip() for value in values or [] for v in value.split(",") if v.strip()]


def _experiment_path(name: str) -> Path:
    path = Path(name)
    if path.suffix in (".yaml", ".yml") and path.is_file():
        return path
    return HARNESS_ROOT / "configs" / "experiments" / f"{name}.yaml"


def resolve_items(
    experiment: str,
    *,
    settings: list[str],
    models: list[str],
    instances: list[str],
    run_id: str | None,
    new_run: bool,
    for_grading: bool,
) -> list[RunItem]:
    """One RunItem per (setting, model). Without --run-id, resume the newest matching run."""
    layout = default_layout()
    specs = expand_experiment(
        _experiment_path(experiment), models=models, settings=settings, instances=instances
    )
    items = []
    for spec in specs:
        template = templates_sha256(layout.templates_root / "prompts", spec.setting)
        fingerprint = spec.fingerprint(template_sha256=template)
        chosen = run_id
        if chosen is None and not new_run:
            found = matching_runs(layout.out_root, spec.setting, spec.model.name, fingerprint)
            chosen = found[0] if found else None
        if chosen is None:
            if for_grading:
                raise ValueError(
                    f"no inference run for {spec.setting.value}/{spec.model.name} with the "
                    "current settings; pass --run-id"
                )
            chosen = spec.default_run_id(template_sha256=template)
        items.append(RunItem(spec, chosen, fingerprint, template))
    return items


ExperimentOpt = Annotated[
    str, typer.Option(help="Experiment name in configs/experiments (or a YAML path).")
]
SettingsOpt = Annotated[
    list[str] | None, typer.Option("--settings", help="Comma-separated settings (default all).")
]
ModelsOpt = Annotated[
    list[str] | None, typer.Option("--models", help="Comma-separated models (default all).")
]
InstancesOpt = Annotated[
    list[str] | None, typer.Option("--instances", help="Comma-separated instance IDs.")
]
RunIdOpt = Annotated[str | None, typer.Option(help="Run ID (default: newest matching run).")]


def _execute(
    *,
    infer: bool,
    grade: bool,
    experiment: str,
    settings: list[str] | None,
    models: list[str] | None,
    instances: list[str] | None,
    run_id: str | None,
    new_run: bool,
    dry_run: bool,
    keep_images: bool,
    timeout_s: float,
) -> None:
    layout = default_layout()
    try:
        items = resolve_items(
            experiment,
            settings=_split(settings),
            models=_split(models),
            instances=_split(instances),
            run_id=run_id,
            new_run=new_run,
            for_grading=grade and not infer,
        )
        wanted = sorted({iid for item in items for iid in item.spec.instances})
        loaded = load_instances(layout.instances_dir, only=wanted)
    except (ValueError, DatasetError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    for item in items:
        paths = item.paths(layout.out_root)
        typer.echo(
            f"{item.spec.setting.value:12} {item.spec.model.name:20} run {item.run_id}  "
            f"spec_access={item.spec.spec_access.value}  "
            f"task_detail={item.spec.task_detail.value}  "
            f"instances={len(item.spec.instances) or len(loaded)}"
        )
        if infer:
            typer.echo(f"    inference  {paths.run_dir(Phase.INFERENCE)}")
        if grade:
            typer.echo(f"    evaluation {paths.run_dir(Phase.EVALUATION)}")
    if dry_run:
        return
    stages = DockerStages(
        evaluator=_evaluator(timeout_s),
        grading_root=layout.grading_root,
        layout=layout,
        acvp=AcvpGrader(root=layout.grading_root, manifest=layout.source_jsonl),
        keep_images=keep_images,
    )
    try:
        outcomes = run_pipeline(
            loaded, items, stages, layout.out_root, infer=infer, grade=grade, echo=typer.echo
        )
    except FingerprintMismatch as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    failed = [o for o in outcomes if o.status == "failed"]
    typer.echo(f"done: {len(outcomes)} steps, {len(failed)} failed")
    raise typer.Exit(code=1 if failed else 0)


@app.command("infer")
def infer_cmd(
    experiment: ExperimentOpt = "paper-main",
    settings: SettingsOpt = None,
    models: ModelsOpt = None,
    instances: InstancesOpt = None,
    run_id: RunIdOpt = None,
    new_run: Annotated[bool, typer.Option(help="Start a new run instead of resuming.")] = False,
    dry_run: Annotated[bool, typer.Option(help="Print the plan only.")] = False,
    keep_images: Annotated[bool, typer.Option(help="Do not delete images afterwards.")] = False,
) -> None:
    """Run agents, instance by instance, into out/inference/<setting>/<model>/<run-id>/."""
    _execute(
        infer=True,
        grade=False,
        experiment=experiment,
        settings=settings,
        models=models,
        instances=instances,
        run_id=run_id,
        new_run=new_run,
        dry_run=dry_run,
        keep_images=keep_images,
        timeout_s=3600,
    )


@app.command("grade")
def grade_cmd(
    experiment: ExperimentOpt = "paper-main",
    settings: SettingsOpt = None,
    models: ModelsOpt = None,
    instances: InstancesOpt = None,
    run_id: RunIdOpt = None,
    dry_run: Annotated[bool, typer.Option(help="Print the plan only.")] = False,
    keep_images: Annotated[bool, typer.Option(help="Do not delete images afterwards.")] = False,
    timeout_s: Annotated[float, typer.Option(help="Per-instance grading timeout.")] = 3600,
) -> None:
    """Grade existing inference runs into out/evaluation/<setting>/<model>/<run-id>/."""
    _execute(
        infer=False,
        grade=True,
        experiment=experiment,
        settings=settings,
        models=models,
        instances=instances,
        run_id=run_id,
        new_run=False,
        dry_run=dry_run,
        keep_images=keep_images,
        timeout_s=timeout_s,
    )


@app.command("run")
def run_cmd(
    experiment: ExperimentOpt = "paper-main",
    settings: SettingsOpt = None,
    models: ModelsOpt = None,
    instances: InstancesOpt = None,
    run_id: RunIdOpt = None,
    new_run: Annotated[bool, typer.Option(help="Start a new run instead of resuming.")] = False,
    dry_run: Annotated[bool, typer.Option(help="Print the plan only.")] = False,
    keep_images: Annotated[bool, typer.Option(help="Do not delete images afterwards.")] = False,
    timeout_s: Annotated[float, typer.Option(help="Per-instance grading timeout.")] = 3600,
) -> None:
    """Infer then grade, instance by instance."""
    _execute(
        infer=True,
        grade=True,
        experiment=experiment,
        settings=settings,
        models=models,
        instances=instances,
        run_id=run_id,
        new_run=new_run,
        dry_run=dry_run,
        keep_images=keep_images,
        timeout_s=timeout_s,
    )


@gate_app.command("gold-evidence")
def gate_gold_evidence(
    runs: Annotated[
        Path, typer.Option(help="Directory of reference runs, one <instance_id>/ each.")
    ],
    output: Annotated[Path, typer.Option(help="New directory for the gate's evaluations.")],
) -> None:
    """Score the archived gold R3 runs from pqc-bench through the bridge; all must resolve.

    This checks the harness-to-evaluator bridge without Docker: every gold run must come back
    VALID and RESOLVED with every target passed.
    """
    layout = default_layout()
    evaluator = _evaluator(600)
    instances = load_instances(layout.instances_dir)
    if output.exists():
        typer.echo(f"error: {output} exists", err=True)
        raise typer.Exit(code=2)
    output.mkdir(parents=True)
    failures = 0
    for instance in instances:
        run_dir = runs / instance.instance_id
        out = output / instance.instance_id
        if not run_dir.is_dir():
            typer.echo(f"{instance.instance_id:34} MISSING run directory")
            failures += 1
            continue
        try:
            evaluator.score_run_dir(
                instance.instance_id, run_dir, out, log=output / f"{instance.instance_id}.log"
            )
            report = read_evaluation(out, instance.instance_id)
        except EvaluatorError as exc:
            typer.echo(f"{instance.instance_id:34} ERROR {exc}")
            failures += 1
            continue
        outcome = classify(report, patch_text="gold")
        ok = outcome.verdict is Verdict.RESOLVED and outcome.f2p.total == len(instance.fail_to_pass)
        failures += not ok
        status = "ok" if ok else "FAIL " + outcome.detail[:120]
        typer.echo(
            f"{instance.instance_id:34} {outcome.verdict.value:18} "
            f"f2p {outcome.f2p.passed}/{outcome.f2p.total}  {status}"
        )
    typer.echo(f"gold evidence: {len(instances) - failures}/{len(instances)} resolved")
    raise typer.Exit(code=1 if failures else 0)


@specs_app.command("verify")
def specs_verify() -> None:
    """Check every locked spec document is present and unmodified."""
    problems = SpecCatalog.load(default_layout().specs_root).verify()
    for problem in problems:
        typer.echo(problem, err=True)
    raise typer.Exit(code=1 if problems else 0)


if __name__ == "__main__":
    app()
