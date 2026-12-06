"""Docker-backed pipeline stages: images, agent run, grading. One instance at a time."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pqcbench.agent.runner import AttemptInputs, InfraError, run_attempt
from pqcbench.config import Setting
from pqcbench.dataset.issues import task_for
from pqcbench.dataset.models import Instance
from pqcbench.dataset.specs import SpecCatalog, load_spec_map
from pqcbench.grading.acvp import AcvpGrader
from pqcbench.grading.patch_policy import apply_test_file_policy, protected_test_paths
from pqcbench.grading.pr_cases import Evaluator, ensure_image, read_evaluation, reference_image_id
from pqcbench.grading.verdict import classify
from pqcbench.images.agent_image import (
    OPENHANDS_VERSION,
    RUNTIME_IMAGE,
    AgentImage,
    build_agent_image,
    ensure_agent_runtime,
)
from pqcbench.images.task_image import (
    ImageError,
    TaskImage,
    build_task_image,
    cleanup_instance,
    probe_task_image,
)
from pqcbench.io_atomic import sha256_text, write_json, write_text
from pqcbench.orchestrate.layout import Phase
from pqcbench.orchestrate.pipeline import RunItem
from pqcbench.orchestrate.records import CaseScore, GradeRecord, Prediction
from pqcbench.orchestrate.timing import Timings
from pqcbench.paths import Layout
from pqcbench.prompts.render import (
    render_continue_prompt,
    render_system_prompt,
    render_task_prompt,
)
from pqcbench.sandbox.network import GatewayError, SpecSettings, check_api_key


def runner_timings(output: Path) -> dict[str, float]:
    """Stage durations the PR-case runner records in ``provenance.stage_timings``."""
    for path in sorted(output.rglob("R3.json")):
        try:
            stages = json.loads(path.read_text(encoding="utf-8"))["provenance"]["stage_timings"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        return {k: float(v.get("duration_seconds", 0.0)) for k, v in stages.items()}
    return {}


class StageNotReady(RuntimeError):
    """The stage cannot run yet (not implemented, or a required service is missing)."""


# vector-rag's `serve`, as the gateway container sees the host.
DEFAULT_SPEC_UPSTREAM = "http://host.docker.internal:8766/search"


def spec_service_info(upstream: str, timeout_s: float = 10) -> dict[str, Any]:
    """The service's /info, fetched from the host side."""
    base = upstream.replace("host.docker.internal", "127.0.0.1").removesuffix("/search")
    with urllib.request.urlopen(f"{base}/info", timeout=timeout_s) as resp:
        return json.loads(resp.read())


def spec_service_problems(info: dict[str, Any], catalog: SpecCatalog) -> list[str]:
    """Indexed documents must be exactly the hash-locked final FIPS PDFs."""
    indexed = info.get("documents") or {}
    expected = {doc.doc_id: doc.pdf_sha256 for doc in catalog.docs.values()}
    problems = [f"{d}: not indexed" for d in sorted(set(expected) - set(indexed))]
    problems += [f"{d}: indexed but not locked" for d in sorted(set(indexed) - set(expected))]
    problems += [
        f"{d}: sha256 {indexed[d][:12]} != locked {sha[:12]}"
        for d, sha in sorted(expected.items())
        if d in indexed and indexed[d] != sha
    ]
    if not info.get("pages_indexed"):
        problems.append("no pages indexed")
    return problems


def _git_head(path: Path) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


@dataclass
class DockerStages:
    evaluator: Evaluator
    grading_root: Path
    layout: Layout | None = None  # needed for inference (prompts, spec documents)
    acvp: AcvpGrader | None = None  # needed for conformance grading
    keep_images: bool = False
    # Spec service URL as seen from the gateway container; rag runs refuse to start without it.
    spec_upstream: str | None = field(
        default_factory=lambda: os.environ.get("PQCBENCH_SPEC_UPSTREAM", DEFAULT_SPEC_UPSTREAM)
    )
    _images: dict[str, TaskImage] = field(default_factory=dict)
    _agent_images: dict[str, AgentImage] = field(default_factory=dict)
    _spec_info: dict[str, Any] | None = None
    _key_checked: bool = False

    def manifest(self, phase: Phase) -> dict[str, Any]:
        if phase is Phase.EVALUATION:
            return {"grader": {"pqc_bench_commit": _git_head(self.grading_root)}}
        record: dict[str, Any] = {
            "agent": {
                "openhands": OPENHANDS_VERSION,
                "runtime_image": RUNTIME_IMAGE,
                "runtime_image_id": ensure_agent_runtime(),
            }
        }
        if self.spec_upstream:
            try:
                record["spec_service"] = spec_service_info(self.spec_upstream)
            except OSError as exc:
                record["spec_service"] = {"error": str(exc)}
        return record

    def checked_spec_service(self) -> dict[str, Any]:
        """Fetch and check the spec service once per run; refuse to start if it is wrong."""
        if self._spec_info is None:
            assert self.layout is not None and self.spec_upstream
            try:
                info = spec_service_info(self.spec_upstream)
            except OSError as exc:
                raise StageNotReady(
                    f"spec service unreachable at {self.spec_upstream} ({exc}); "
                    "start it with `uv run vector-rag serve` in vector-rag/"
                ) from exc
            problems = spec_service_problems(info, SpecCatalog.load(self.layout.specs_root))
            if problems:
                raise StageNotReady("spec service index is wrong: " + "; ".join(problems))
            self._spec_info = info
        return self._spec_info

    def prepare(self, instance: Instance, timings: Timings) -> None:
        iid = instance.instance_id
        expected = reference_image_id(self.grading_root, instance.grading.reference)
        with timings.stage("image_pull"):
            source = ensure_image(instance.execution.base_image, expected)
        with timings.stage("task_image_build"):
            task = build_task_image(instance, source, expected)
        self._images[iid] = task
        with timings.stage("leak_probe"):
            probe = probe_task_image(instance, task.ref)
        if not probe.ok:
            raise ImageError(f"leak probe failed: {'; '.join(probe.failures())}")
        with timings.stage("agent_image_build"):
            self._agent_images[iid] = build_agent_image(iid, task)

    def cleanup(self, instance: Instance, timings: Timings) -> None:
        task = self._images.pop(instance.instance_id, None)
        self._agent_images.pop(instance.instance_id, None)
        if self.keep_images:
            return
        with timings.stage("cleanup"):
            # A locally built base cannot be pulled again after cleanup.
            sources = [task.source_id] if task and not instance.execution.base_image.startswith("sha256:") else []
            cleanup_instance(instance.instance_id, sources)

    def attempt_inputs(self, item: RunItem, instance: Instance, sample: int) -> AttemptInputs:
        if self.layout is None:
            raise StageNotReady("inference needs the dataset layout")
        spec = item.spec
        if spec.spec_access.uses_files:
            raise StageNotReady("spec_access with files is not implemented yet")
        names = load_spec_map(self.layout.spec_map_file).get(instance.instance_id, ())
        docs = SpecCatalog.load(self.layout.specs_root).resolve(names)
        spec_settings = None
        images = spec.retrieval.images and "image" in spec.model.input_modalities
        if spec.spec_access.uses_rag:
            if not self.spec_upstream:
                raise StageNotReady("spec_access is rag but PQCBENCH_SPEC_UPSTREAM is empty")
            self.checked_spec_service()
            spec_settings = SpecSettings(
                upstream=self.spec_upstream,
                docs=tuple(doc.doc_id for doc in docs),
                max_k=spec.retrieval.max_k,
                max_calls=spec.retrieval.calls_per_instance,
                images=images,
                images_in_context=spec.retrieval.images_in_context,
            )
        templates = self.layout.templates_root / "prompts"
        system = render_system_prompt(
            templates,
            setting=spec.setting,
            spec_access=spec.spec_access,
            retrieval=spec.retrieval,
            images=images,
            task_detail=spec.task_detail,
        )
        task = render_task_prompt(
            templates,
            setting=spec.setting,
            instance=instance,
            task=task_for(instance, spec.setting),
            spec_docs=docs,
            spec_access=spec.spec_access,
            task_detail=spec.task_detail,
        )
        return AttemptInputs(
            spec=spec,
            instance=instance,
            sample=sample,
            run_id=item.run_id,
            fingerprint=item.fingerprint,
            system_prompt=system.text,
            task_prompt=task.text,
            continue_prompt=render_continue_prompt(templates, remaining=None),
            spec_settings=spec_settings,
        )

    def infer(
        self, item: RunItem, instance: Instance, sample: int, out_dir: Path, timings: Timings
    ) -> Prediction:
        if not self._key_checked:
            try:
                check_api_key()
            except GatewayError as exc:
                raise StageNotReady(str(exc)) from exc
            self._key_checked = True
        inputs = self.attempt_inputs(item, instance, sample)
        write_text(out_dir / "system_prompt.md", inputs.system_prompt)
        write_text(out_dir / "task_prompt.md", inputs.task_prompt)
        image = self._agent_images[instance.instance_id]
        failures = []
        for attempt in range(1, item.spec.limits.infra_attempts + 1):
            try:
                prediction = run_attempt(inputs, image, out_dir, timings)
                return prediction.model_copy(update={"attempts": attempt})
            except InfraError as exc:
                failures.append(f"attempt {attempt}: {exc}")
                kept = out_dir / f"infra-{attempt}"
                kept.mkdir(parents=True, exist_ok=True)
                for path in list(out_dir.iterdir()):
                    if not path.name.startswith("infra-") and path.suffix != ".md":
                        shutil.move(str(path), kept / path.name)
        raise InfraError("; ".join(failures))

    def _grade_pr_cases(
        self, instance: Instance, graded: str | None, out_dir: Path, timings: Timings
    ) -> tuple[Any, int, int]:
        """The developer's tests on the graded patch: (outcome, passed, total)."""
        targets = len(instance.graded_tests)
        if graded is None or not graded.strip():
            return classify({}, patch_text=graded), 0, targets
        output = out_dir / "pr_cases"
        if output.exists():
            output.rename(out_dir / f"pr_cases.prev-{int(time.time())}")
        with timings.stage("grade_pr_cases"):
            self.evaluator.evaluate(
                {instance.instance_id: graded},
                output,
                log=out_dir / "evaluator.log",
                scrubbed_image=self._images[instance.instance_id].image_id,
            )
        report = read_evaluation(output, instance.instance_id)
        for stage, seconds in runner_timings(output).items():
            timings.add(f"grade.{stage}", seconds)
        outcome = classify(report, patch_text=graded)
        passed = outcome.f2p.passed + outcome.p2p.passed
        return outcome, passed, outcome.f2p.total + outcome.p2p.total or targets

    def _grade_acvp(
        self, instance: Instance, graded: str | None, out_dir: Path, timings: Timings
    ) -> CaseScore:
        """Every published ACVP case of the instance's vector sets, on the graded patch."""
        if self.acvp is None:
            raise StageNotReady("conformance grading needs the ACVP grader")
        iid = instance.instance_id
        if graded is None or not graded.strip():
            total = self.acvp.published_cases(iid)
            return CaseScore(passed=0, total=total, not_run=total)
        output = out_dir / "acvp"
        if output.exists():
            output.rename(out_dir / f"acvp.prev-{int(time.time())}")
        patch_file = out_dir / "acvp-input.patch"
        write_text(patch_file, graded)
        with timings.stage("grade_acvp"):
            score = self.acvp.grade(
                iid, self._images[iid].image_id, output,
                log=out_dir / "acvp.log", patch=patch_file,
            )  # fmt: skip
        return CaseScore(passed=score.passed, total=score.total, not_run=score.not_run)

    def grade(
        self,
        item: RunItem,
        instance: Instance,
        prediction: Prediction,
        inference_dir: Path,
        out_dir: Path,
        timings: Timings,
    ) -> GradeRecord:
        patch_path = (
            inference_dir / prediction.model_patch_path if prediction.model_patch_path else None
        )
        patch = patch_path.read_text(encoding="utf-8") if patch_path else None
        policy = apply_test_file_policy(
            patch or "", protected_test_paths(instance.test_patch_path, instance.patch_path)
        )
        graded = policy.graded_patch if patch is not None else None
        if graded is not None:
            write_text(out_dir / "graded.patch", graded)
        write_json(
            out_dir / "patch_policy.json",
            {
                "new_tests_kept": policy.new_tests_kept,
                "new_tests_discarded": policy.new_tests_discarded,
                "existing_tests_modified": policy.existing_tests_modified,
                "kept_paths": policy.kept_paths,
            },
        )
        outcome, passed, total = self._grade_pr_cases(instance, graded, out_dir, timings)
        pr_cases = CaseScore(passed=passed, total=total)
        verdict, resolved = outcome.verdict.value, outcome.resolved
        acvp = None
        if item.spec.setting is Setting.CONFORMANCE:
            # The change must work (developer tests) and conform (every ACVP case).
            acvp = self._grade_acvp(instance, graded, out_dir, timings)
            resolved = pr_cases.complete and acvp.complete
            if outcome.resolved and not acvp.complete:
                verdict = "ACVP_FAILED"
        return GradeRecord(
            instance_id=instance.instance_id,
            setting=item.spec.setting,
            sample=prediction.sample,
            run_id=item.run_id,
            inference_fingerprint=prediction.fingerprint,
            model_patch_sha256=prediction.model_patch_sha256,
            graded_patch_sha256=sha256_text(graded) if graded is not None else None,
            verdict=verdict,
            resolved=resolved,
            scored=outcome.verdict.is_scored,
            pr_cases=pr_cases,
            acvp=acvp,
            state=outcome.state,
            detail=outcome.detail,
            existing_tests_modified=bool(policy.existing_tests_modified),
        )
