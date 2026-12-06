"""Sequential pipeline, output layout, resume across phases, summaries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pqcbench.config import RunSpec
from pqcbench.dataset.loader import load_instances
from pqcbench.dataset.models import Instance
from pqcbench.io_atomic import sha256_file, write_text
from pqcbench.orchestrate.layout import Phase, matching_runs
from pqcbench.orchestrate.pipeline import RunItem, run_pipeline
from pqcbench.orchestrate.records import CaseScore, ExitStatus, GradeRecord, Prediction
from pqcbench.orchestrate.timing import Timings
from tests.conftest import make_row

MODEL = {"name": "m", "litellm_model": "openrouter/v/m", "provider": {"only": ["v"]}}


def _item(setting: str = "correctness", model: str = "m", fp: str = "fp") -> RunItem:
    spec = RunSpec.model_validate(
        {"run_name": "r", "setting": setting, "model": {**MODEL, "name": model}}
    )
    return RunItem(spec, "run1", fp, "t")


class FakeStages:
    def __init__(self, *, fail_infer: set[str] = frozenset(), fail_prepare: bool = False) -> None:
        self.events: list[str] = []
        self.fail_infer = fail_infer
        self.fail_prepare = fail_prepare

    def manifest(self, phase: Phase) -> dict[str, Any]:
        return {"fake": phase.value}

    def prepare(self, instance: Instance, timings: Timings) -> None:
        self.events.append(f"prepare {instance.instance_id}")
        with timings.stage("image_pull"):
            if self.fail_prepare:
                raise RuntimeError("pull failed")

    def cleanup(self, instance: Instance, timings: Timings) -> None:
        self.events.append(f"cleanup {instance.instance_id}")

    def infer(self, item, instance, sample, out_dir, timings) -> Prediction:  # type: ignore[no-untyped-def]
        self.events.append(f"infer {instance.instance_id} {item.spec.model.name}")
        if instance.instance_id in self.fail_infer:
            raise RuntimeError("agent crashed")
        with timings.stage("agent"):
            write_text(out_dir / "model.patch", "diff --git a/x b/x\n")
        run_dir = out_dir.parents[1]
        return Prediction(
            instance_id=instance.instance_id,
            setting=item.spec.setting,
            sample=sample,
            run_id=item.run_id,
            fingerprint=item.fingerprint,
            attempts=1,
            exit_status=ExitStatus.FINISHED,
            model_patch_path=str((out_dir / "model.patch").relative_to(run_dir)),
            model_patch_sha256=sha256_file(out_dir / "model.patch"),
        )

    def grade(self, item, instance, prediction, inference_dir, out_dir, timings) -> GradeRecord:  # type: ignore[no-untyped-def]
        self.events.append(f"grade {instance.instance_id} {item.spec.model.name}")
        return GradeRecord(
            instance_id=instance.instance_id,
            setting=item.spec.setting,
            sample=prediction.sample,
            run_id=item.run_id,
            inference_fingerprint=prediction.fingerprint,
            model_patch_sha256=prediction.model_patch_sha256,
            graded_patch_sha256=prediction.model_patch_sha256,
            verdict="RESOLVED",
            resolved=True,
            scored=True,
            pr_cases=CaseScore(passed=3, total=3),
        )


@pytest.fixture
def instances(tmp_path: Path) -> list[Instance]:
    from pqcbench.dataset.importer import import_dataset

    source = tmp_path / "src.jsonl"
    rows = [make_row(), make_row(instance_id="demo__repo-2")]
    source.write_text("".join(json.dumps(r) + "\n" for r in rows))
    import_dataset(source, tmp_path / "instances")
    return load_instances(tmp_path / "instances")


def test_instance_by_instance_with_cleanup_and_layout(
    tmp_path: Path, instances: list[Instance]
) -> None:
    out = tmp_path / "out"
    stages = FakeStages()
    items = [_item(model="a"), _item(model="b")]
    outcomes = run_pipeline(instances, items, stages, out, infer=True, grade=True, echo=str)
    assert stages.events == [
        "prepare demo__repo-1",
        "infer demo__repo-1 a",
        "grade demo__repo-1 a",
        "infer demo__repo-1 b",
        "grade demo__repo-1 b",
        "cleanup demo__repo-1",
        "prepare demo__repo-2",
        "infer demo__repo-2 a",
        "grade demo__repo-2 a",
        "infer demo__repo-2 b",
        "grade demo__repo-2 b",
        "cleanup demo__repo-2",
    ]
    assert all(o.status == "done" for o in outcomes)
    attempt = out / "inference" / "correctness" / "a" / "run1" / "demo__repo-1" / "s0"
    assert (attempt / "prediction.json").is_file() and (attempt / "model.patch").is_file()
    timings = json.loads((attempt / "timings.json").read_text())
    assert set(timings["instance"]) == {"image_pull"} and set(timings["attempt"]) == {"agent"}
    evaluation = out / "evaluation" / "correctness" / "a" / "run1"
    assert json.loads((evaluation / "demo__repo-1" / "s0" / "result.json").read_text())["resolved"]
    summary = json.loads((evaluation / "summary.json").read_text())
    assert (summary["resolved"], summary["scored"], summary["mean_pr_case_pass_rate"]) == (
        2,
        2,
        1.0,
    )
    assert (evaluation / "summary.csv").read_text().startswith("instance_id,")
    manifest = json.loads((out / "inference/correctness/a/run1/run.json").read_text())
    assert manifest["fingerprint"] == "fp" and manifest["fake"] == "inference"
    assert matching_runs(out, items[0].spec.setting, "a", "fp") == ["run1"]

    # Resume: everything is done, so no image is pulled again.
    stages2 = FakeStages()
    run_pipeline(instances, items, stages2, out, infer=True, grade=True, echo=str)
    assert stages2.events == []


def test_failures_are_recorded_and_cleanup_always_runs(
    tmp_path: Path, instances: list[Instance]
) -> None:
    out = tmp_path / "out"
    stages = FakeStages(fail_infer={"demo__repo-1"})
    outcomes = run_pipeline(instances, [_item()], stages, out, infer=True, grade=True, echo=str)
    assert "cleanup demo__repo-1" in stages.events and "grade demo__repo-1 m" not in stages.events
    failed = [o for o in outcomes if o.status == "failed"]
    assert [(o.instance_id, o.phase) for o in failed] == [("demo__repo-1", Phase.INFERENCE)]
    failure = out / "inference/correctness/m/run1/demo__repo-1/s0/failure.json"
    assert json.loads(failure.read_text())["stage"] == "infer"
    summary = json.loads((out / "inference/correctness/m/run1/summary.json").read_text())
    assert summary["failures"] == 1

    stages = FakeStages(fail_prepare=True)
    run_pipeline(
        instances, [_item(fp="fp2")], stages, tmp_path / "o2", infer=True, grade=False, echo=str
    )
    assert stages.events == [
        "prepare demo__repo-1",
        "cleanup demo__repo-1",
        "prepare demo__repo-2",
        "cleanup demo__repo-2",
    ]


def test_grade_only_uses_existing_predictions(tmp_path: Path, instances: list[Instance]) -> None:
    out = tmp_path / "out"
    item = _item()
    run_pipeline(instances[:1], [item], FakeStages(), out, infer=True, grade=False, echo=str)
    stages = FakeStages()
    outcomes = run_pipeline(instances, [item], stages, out, infer=False, grade=True, echo=str)
    assert stages.events == ["prepare demo__repo-1", "grade demo__repo-1 m", "cleanup demo__repo-1"]
    assert [(o.instance_id, o.status) for o in outcomes] == [
        ("demo__repo-1", "done"),
        ("demo__repo-2", "skipped"),
    ]


def test_instance_filter_from_the_run_spec(tmp_path: Path, instances: list[Instance]) -> None:
    item = _item()
    item = RunItem(item.spec.model_copy(update={"instances": ("demo__repo-2",)}), "run1", "fp", "t")
    stages = FakeStages()
    run_pipeline(instances, [item], stages, tmp_path / "out", infer=True, grade=False, echo=str)
    assert stages.events == ["prepare demo__repo-2", "infer demo__repo-2 m", "cleanup demo__repo-2"]


def test_probe_parsing_fails_closed() -> None:
    from pqcbench.images.task_image import _post_image_blobs, parse_probe

    result = parse_probe("no_refs\tok\t0 refs\nno_gold_blobs\tFAIL\t2 present\n")
    assert not result.ok and result.failures() == ["no_gold_blobs: 2 present"]
    assert not parse_probe("").ok
    diff = [
        "diff --git a/x.rs b/x.rs\n",
        "index 1111111..2222222 100644\n",
        "diff --git a/gone.rs b/gone.rs\n",
        "index 3333333..0000000\n",
    ]
    assert list(_post_image_blobs(diff)) == [("2222222", "x.rs")]


def test_runner_timings_read_from_the_runner_phase_file(tmp_path) -> None:
    from pqcbench.orchestrate.stages import runner_timings

    phase = tmp_path / "pr_cases" / "cloudflare__circl-470"
    phase.mkdir(parents=True)
    timing = {"build": {"start": "a", "end": "b", "duration_seconds": 14.27}}
    (phase / "R3.json").write_text(json.dumps({"provenance": {"stage_timings": timing}}))
    assert runner_timings(tmp_path / "pr_cases") == {"build": 14.27}
    assert runner_timings(tmp_path / "missing") == {}


def test_spec_service_must_index_exactly_the_locked_documents() -> None:
    from pqcbench.dataset.specs import SpecCatalog
    from pqcbench.orchestrate.stages import spec_service_problems
    from pqcbench.paths import default_layout

    catalog = SpecCatalog.load(default_layout().specs_root)
    good = {d.doc_id: d.pdf_sha256 for d in catalog.docs.values()}
    assert len(good) == 3
    assert spec_service_problems({"pages_indexed": 182, "documents": good}, catalog) == []
    bad = dict(good, **{"FIPS-203-ML-KEM-final": "0" * 64, "FIPS-203-ipd": "1" * 64})
    del bad["FIPS-205-SLH-DSA-final"]
    problems = spec_service_problems({"pages_indexed": 0, "documents": bad}, catalog)
    assert any("FIPS-205-SLH-DSA-final: not indexed" in p for p in problems)
    assert any("FIPS-203-ipd: indexed but not locked" in p for p in problems)
    assert any("FIPS-203-ML-KEM-final: sha256" in p for p in problems)
    assert "no pages indexed" in problems


def test_task_image_commit_clears_the_scrub_entrypoint() -> None:
    from pqcbench.images.task_image import config_changes

    # No entrypoint in the source: [""] (Docker's "none"), since [] would keep `sleep`.
    assert config_changes({"Entrypoint": None, "Cmd": ["/bin/bash"]}) == [
        "--change", 'ENTRYPOINT [""]', "--change", 'CMD ["/bin/bash"]'
    ]  # fmt: skip
    assert config_changes({"Entrypoint": ["/init"], "Cmd": None}) == [
        "--change", 'ENTRYPOINT ["/init"]', "--change", "CMD []"
    ]  # fmt: skip


def test_probe_allowlist_is_exact_and_still_checked_in_history(
    tmp_path: Path, instances: list[Instance], monkeypatch: pytest.MonkeyPatch
) -> None:
    from pqcbench.images import task_image

    instance = instances[0]
    instance.patch_path.write_text(
        "diff --git a/x.go b/x.go\nindex 1111111..2222222 100644\n"
        "diff --git a/y.go b/y.go\nindex 3333333..4444444 100644\n"
    )
    blob, path = "2222222", "x.go"
    monkeypatch.setattr(
        task_image, "PROBE_ALLOWED_GOLD_BLOBS", {instance.instance_id: {(blob, path): "why"}}
    )
    task_image.write_probe_inputs(instance, tmp_path / "probe")
    assert (tmp_path / "probe/gold_blobs.txt").read_text().split() == ["4444444"]
    assert (tmp_path / "probe/allowed_gold_blobs.txt").read_text() == f"{blob}\t{path}\n"
    # The worktree check keeps every gold file, including the allowed one.
    assert f"{blob}\t{path}" in (tmp_path / "probe/gold_files.txt").read_text()
    # Other instances get no exception and an empty allowlist.
    task_image.write_probe_inputs(instances[1], tmp_path / "other")
    assert (tmp_path / "other/allowed_gold_blobs.txt").read_text() == ""
    # A stale entry (not in the gold patch) fails instead of silently widening the probe.
    monkeypatch.setattr(
        task_image, "PROBE_ALLOWED_GOLD_BLOBS", {instance.instance_id: {("deadbeef00", path): "x"}}
    )
    with pytest.raises(task_image.ImageError, match="allowlist"):
        task_image.write_probe_inputs(instance, tmp_path / "stale")
    assert "allowed_gold_in_history" in task_image.EXPECTED_CHECKS


def test_real_probe_allowlist_matches_the_dataset() -> None:
    from pqcbench.images.task_image import PROBE_ALLOWED_GOLD_BLOBS

    # One reviewed exception only; adding another needs the same review.
    assert set(PROBE_ALLOWED_GOLD_BLOBS) == {"openssl__openssl-26715-b"}
    assert all(len(v) == 1 for v in PROBE_ALLOWED_GOLD_BLOBS.values())
