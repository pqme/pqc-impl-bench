"""Sequential, instance-by-instance driver for inference and grading.

For each instance: prepare its images once, run every pending (setting, model, sample) attempt,
then clean up, even after a failure. Only one container workload runs at a time.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pqcbench import __version__
from pqcbench.config import RunSpec
from pqcbench.dataset.models import Instance
from pqcbench.io_atomic import write_json
from pqcbench.orchestrate.layout import RUN_MANIFEST, Phase, RunPaths
from pqcbench.orchestrate.records import Failure, GradeRecord, Prediction
from pqcbench.orchestrate.resume import (
    PREDICTION_FILE,
    RESULT_FILE,
    assert_run_fingerprint,
    check_done,
    check_graded,
)
from pqcbench.orchestrate.timing import Timings
from pqcbench.report.summary import write_summaries

TIMINGS_FILE = "timings.json"
FAILURE_FILE = "failure.json"


@dataclass(frozen=True)
class RunItem:
    """One (setting, model) run with a resolved run ID."""

    spec: RunSpec
    run_id: str
    fingerprint: str
    template_sha256: str

    def paths(self, out_root: Path) -> RunPaths:
        return RunPaths(out_root, self.spec.setting, self.spec.model.name, self.run_id)

    def covers(self, instance_id: str) -> bool:
        return not self.spec.instances or instance_id in self.spec.instances


class Stages(Protocol):
    def prepare(self, instance: Instance, timings: Timings) -> None: ...

    def infer(
        self, item: RunItem, instance: Instance, sample: int, out_dir: Path, timings: Timings
    ) -> Prediction: ...

    def grade(
        self,
        item: RunItem,
        instance: Instance,
        prediction: Prediction,
        inference_dir: Path,
        out_dir: Path,
        timings: Timings,
    ) -> GradeRecord: ...

    def cleanup(self, instance: Instance, timings: Timings) -> None: ...

    def manifest(self, phase: Phase) -> dict[str, Any]: ...


@dataclass
class Outcome:
    instance_id: str
    setting: str
    model: str
    sample: int
    phase: Phase
    status: str  # done | skipped | failed
    detail: str = ""


@dataclass
class _Work:
    item: RunItem
    sample: int
    infer: bool
    grade: bool
    prediction: Prediction | None = None
    timings: dict[Path, Timings] = field(default_factory=dict)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_manifest(directory: Path, payload: dict[str, Any]) -> None:
    path = directory / RUN_MANIFEST
    if not path.is_file():
        write_json(path, {**payload, "created_at": _now(), "harness_version": __version__})


def _failure(directory: Path, stage: str, exc: BaseException) -> str:
    message = f"{type(exc).__name__}: {exc}"
    write_json(
        directory / FAILURE_FILE,
        Failure(stage=stage, error_class=type(exc).__name__, message=str(exc)[:4000]).model_dump(),
    )
    return message


def _plan(
    instance: Instance,
    items: Sequence[RunItem],
    out_root: Path,
    *,
    infer: bool,
    grade: bool,
    outcomes: list[Outcome],
) -> list[_Work]:
    work = []
    for item in items:
        if not item.covers(instance.instance_id):
            continue
        paths = item.paths(out_root)
        for sample in range(item.spec.samples):
            decision = check_done(
                paths.run_dir(Phase.INFERENCE), instance.instance_id, sample, item.fingerprint
            )
            need_infer = infer and not decision.done
            if grade and not infer and not decision.done:
                outcomes.append(
                    Outcome(
                        instance.instance_id,
                        item.spec.setting,
                        item.spec.model.name,
                        sample,
                        Phase.EVALUATION,
                        "skipped",
                        "no prediction",
                    )
                )
                continue
            need_grade = grade and (
                need_infer
                or decision.prediction is None
                or not check_graded(
                    paths.attempt_dir(Phase.EVALUATION, instance.instance_id, sample),
                    decision.prediction,
                )
            )
            if need_infer or need_grade:
                work.append(_Work(item, sample, need_infer, need_grade, decision.prediction))
    return work


def run_pipeline(
    instances: Sequence[Instance],
    items: Sequence[RunItem],
    stages: Stages,
    out_root: Path,
    *,
    infer: bool,
    grade: bool,
    echo: Callable[[str], None] = print,
) -> list[Outcome]:
    for item in items:
        paths = item.paths(out_root)
        base = {
            "run_id": item.run_id,
            "fingerprint": item.fingerprint,
            "setting": item.spec.setting.value,
            "model": item.spec.model.name,
        }
        if infer:
            assert_run_fingerprint(paths.run_dir(Phase.INFERENCE), item.fingerprint)
            _write_manifest(
                paths.run_dir(Phase.INFERENCE),
                {
                    **base,
                    "spec": item.spec.model_dump(mode="json"),
                    "template_sha256": item.template_sha256,
                    **stages.manifest(Phase.INFERENCE),
                },
            )
        if grade:
            _write_manifest(
                paths.run_dir(Phase.EVALUATION), {**base, **stages.manifest(Phase.EVALUATION)}
            )

    outcomes: list[Outcome] = []
    for instance in instances:
        iid = instance.instance_id
        work = _plan(instance, items, out_root, infer=infer, grade=grade, outcomes=outcomes)
        if not work:
            echo(f"{iid}: nothing to do")
            continue
        echo(f"{iid}: {len(work)} attempt(s)")
        instance_timings = Timings()
        touched: dict[Path, Timings] = {}
        try:
            try:
                stages.prepare(instance, instance_timings)
            except Exception as exc:
                for w in work:
                    phase = Phase.INFERENCE if w.infer else Phase.EVALUATION
                    directory = w.item.paths(out_root).attempt_dir(phase, iid, w.sample)
                    detail = _failure(directory, "prepare", exc)
                    outcomes.append(
                        Outcome(
                            iid,
                            w.item.spec.setting,
                            w.item.spec.model.name,
                            w.sample,
                            phase,
                            "failed",
                            detail,
                        )
                    )
                echo(f"{iid}: prepare failed: {exc}")
                continue
            for w in work:
                _run_work(w, instance, stages, out_root, outcomes, touched, echo)
        finally:
            try:
                stages.cleanup(instance, instance_timings)
            finally:
                for directory, timings in touched.items():
                    write_json(
                        directory / TIMINGS_FILE,
                        {"instance": instance_timings.as_dict(), "attempt": timings.as_dict()},
                    )

    for item in items:
        paths = item.paths(out_root)
        if infer:
            write_summaries(paths.run_dir(Phase.INFERENCE), Phase.INFERENCE)
        if grade:
            write_summaries(paths.run_dir(Phase.EVALUATION), Phase.EVALUATION)
    return outcomes


def _run_work(
    w: _Work,
    instance: Instance,
    stages: Stages,
    out_root: Path,
    outcomes: list[Outcome],
    touched: dict[Path, Timings],
    echo: Callable[[str], None],
) -> None:
    iid, item = instance.instance_id, w.item
    paths = item.paths(out_root)
    label = f"{iid} {item.spec.setting.value}/{item.spec.model.name}/s{w.sample}"

    def record(phase: Phase, status: str, detail: str = "") -> None:
        outcomes.append(
            Outcome(iid, item.spec.setting, item.spec.model.name, w.sample, phase, status, detail)
        )
        echo(f"  {label} {phase.value}: {status} {detail}".rstrip())

    prediction = w.prediction
    if w.infer:
        directory = paths.attempt_dir(Phase.INFERENCE, iid, w.sample)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / FAILURE_FILE).unlink(missing_ok=True)
        timings = touched.setdefault(directory, Timings())
        try:
            prediction = stages.infer(item, instance, w.sample, directory, timings)
        except Exception as exc:
            record(Phase.INFERENCE, "failed", _failure(directory, "infer", exc))
            return
        write_json(directory / PREDICTION_FILE, prediction.model_dump(mode="json"))
        record(Phase.INFERENCE, "done", prediction.exit_status.value)
    if not w.grade or prediction is None:
        return
    if not prediction.exit_status.is_terminal:
        record(Phase.EVALUATION, "skipped", "inference ended in an infra error")
        return
    directory = paths.attempt_dir(Phase.EVALUATION, iid, w.sample)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / FAILURE_FILE).unlink(missing_ok=True)
    timings = touched.setdefault(directory, Timings())
    try:
        result = stages.grade(
            item, instance, prediction, paths.run_dir(Phase.INFERENCE), directory, timings
        )
    except Exception as exc:
        record(Phase.EVALUATION, "failed", _failure(directory, "grade", exc))
        return
    write_json(directory / RESULT_FILE, result.model_dump(mode="json"))
    record(Phase.EVALUATION, "done", result.verdict)
