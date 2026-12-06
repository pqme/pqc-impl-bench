"""Render the system and task prompts from Jinja templates.

The system prompt is added to OpenHands' own and describes only the tools the run enables.
The task prompt names the language, not the project. Template hashes feed the run
fingerprint, so editing a prompt starts a new run.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from pqcbench.config import RetrievalConfig, Setting, SpecAccess, TaskDetail
from pqcbench.dataset.issues import render_task_markdown
from pqcbench.dataset.models import Instance, TaskSpec
from pqcbench.dataset.specs import SpecDoc
from pqcbench.io_atomic import canonical_json, sha256_file, sha256_text

TEMPLATE_FILES: dict[Setting, str] = {
    Setting.CORRECTNESS: "correctness.md.j2",
    Setting.CONFORMANCE: "conformance.md.j2",
}
SYSTEM_TEMPLATE = "system.md.j2"
CONTINUE_TEMPLATE = "continue.md.j2"
SPEC_CONTAINER_DIR = "/workspace/specs"


@dataclass(frozen=True)
class RenderedPrompt:
    text: str
    sha256: str
    template_sha256: str


def _environment(templates_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(templates_dir)),
        undefined=StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def templates_sha256(templates_dir: Path, setting: Setting) -> str:
    """Hash of every template a run of this setting uses (system, task and continue)."""
    names = (SYSTEM_TEMPLATE, TEMPLATE_FILES[setting], CONTINUE_TEMPLATE)
    return sha256_text(canonical_json({n: sha256_file(templates_dir / n) for n in names}))


def render_system_prompt(
    templates_dir: Path,
    *,
    setting: Setting,
    spec_access: SpecAccess,
    retrieval: RetrievalConfig,
    images: bool | None = None,  # whether spec_search returns page images; default: retrieval
    task_detail: TaskDetail = TaskDetail.FULL,
) -> RenderedPrompt:
    text = (
        _environment(templates_dir)
        .get_template(SYSTEM_TEMPLATE)
        .render(
            setting=setting.value,
            spec_access_rag=spec_access.uses_rag,
            spec_access_files=spec_access.uses_files,
            spec_dir=SPEC_CONTAINER_DIR,
            max_k=retrieval.max_k,
            default_k=retrieval.max_k,
            calls_per_task=retrieval.calls_per_instance,
            spec_images=retrieval.images if images is None else images,
            images_in_context=retrieval.images_in_context,
            task_interface=task_detail is TaskDetail.FULL,
        )
    )
    return RenderedPrompt(
        text=text,
        sha256=sha256_text(text),
        template_sha256=templates_sha256(templates_dir, setting),
    )


def spec_revision_text(docs: tuple[SpecDoc, ...]) -> str:
    if not docs:
        return "the specification named in the task"
    names = ", ".join(f"`{doc.doc_id}`" for doc in docs)
    plural = "these specification documents" if len(docs) > 1 else "this specification document"
    return f"{plural}: {names}"


def render_task_prompt(
    templates_dir: Path,
    *,
    setting: Setting,
    instance: Instance,
    task: TaskSpec,
    spec_docs: tuple[SpecDoc, ...],
    spec_access: SpecAccess,
    task_detail: TaskDetail = TaskDetail.FULL,
) -> RenderedPrompt:
    template = _environment(templates_dir).get_template(TEMPLATE_FILES[setting])
    full = task_detail is TaskDetail.FULL
    spec_files = (
        [f"{SPEC_CONTAINER_DIR}/{doc.name}" for doc in spec_docs] if spec_access.uses_files else []
    )
    text = template.render(
        language=instance.language,
        issue_markdown=render_task_markdown(task, statement_only=not full).strip(),
        task_interface=full,
        spec_revision_text=spec_revision_text(spec_docs),
        spec_access_rag=spec_access.uses_rag,
        spec_files=spec_files,
    )
    return RenderedPrompt(
        text=text,
        sha256=sha256_text(text),
        template_sha256=templates_sha256(templates_dir, setting),
    )


def render_continue_prompt(templates_dir: Path, *, remaining: int | None) -> str:
    return _environment(templates_dir).get_template(CONTINUE_TEMPLATE).render(remaining=remaining)
