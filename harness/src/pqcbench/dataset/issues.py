"""Validate and render the model-visible task text (``issue`` or ``acvp_issue``).

Fails closed on unexpected keys or grading/audit markers, so they never reach a model.
"""

from __future__ import annotations

import re
from typing import Any

from pqcbench.config import Setting
from pqcbench.dataset.models import Instance, InterfaceItem, TaskSpec

TASK_KEYS = frozenset({"problem_statement", "requirements", "interface"})
INTERFACE_KEYS = frozenset({"name", "kind", "location", "description"})

# Text that must never appear in model-visible fields: audit sections and grading-case IDs.
FORBIDDEN = re.compile(
    r"Leakage Audit|Reconstruction Evidence|Adjudication|Verification Scope|annotator-only"
    r"|FAIL_TO_PASS|PASS_TO_PASS|\bTgID_\d+|\bTcID_\d+",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^(#{1,6})\s+(\S.*?)\s*$", re.MULTILINE)
_FENCE = re.compile(r"^\s*(```|~~~)")


class IssueError(ValueError):
    """The task text is malformed or would expose material the model must not see."""


def _headings_outside_fences(text: str) -> list[tuple[int, str]]:
    found = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            match = _HEADING.match(line)
            if match:
                found.append((len(match.group(1)), match.group(2)))
    return found


def parse_task(raw: Any, where: str) -> TaskSpec:
    if not isinstance(raw, dict) or set(raw) != TASK_KEYS:
        keys = sorted(raw) if isinstance(raw, dict) else type(raw).__name__
        raise IssueError(f"{where}: expected exactly {sorted(TASK_KEYS)}, got {keys}")

    statement = raw["problem_statement"]
    if not isinstance(statement, str) or not statement.strip():
        raise IssueError(f"{where}: empty problem_statement")
    headings = _headings_outside_fences(statement)
    if not headings or headings[0][0] != 1:
        raise IssueError(f"{where}: problem_statement must start with a '# ' title")
    extra = [
        title for level, title in headings[1:] if not (level == 2 and title == "Problem Statement")
    ]
    if extra or len(headings) > 2:
        raise IssueError(f"{where}: unexpected headings in problem_statement: {extra or headings}")

    requirements = raw["requirements"]
    if not isinstance(requirements, list) or not requirements:
        raise IssueError(f"{where}: requirements must be a non-empty list")
    if not all(isinstance(r, str) and r.strip() for r in requirements):
        raise IssueError(f"{where}: requirements must be non-empty strings")

    interface = raw["interface"]
    if not isinstance(interface, list):
        raise IssueError(f"{where}: interface must be a list")
    items = []
    for index, item in enumerate(interface):
        if not isinstance(item, dict) or set(item) != INTERFACE_KEYS:
            raise IssueError(
                f"{where}: interface[{index}] must have exactly {sorted(INTERFACE_KEYS)}"
            )
        if not all(isinstance(item[k], str) and item[k].strip() for k in INTERFACE_KEYS):
            raise IssueError(f"{where}: interface[{index}] has an empty field")
        items.append(InterfaceItem(**{k: item[k].strip() for k in INTERFACE_KEYS}))

    spec = TaskSpec(
        problem_statement=statement.strip(),
        requirements=tuple(r.strip() for r in requirements),
        interface=tuple(items),
    )
    leak = FORBIDDEN.search(render_task_markdown(spec))
    if leak:
        raise IssueError(f"{where}: model-visible text contains {leak.group(0)!r}")
    return spec


# The conformance statements' closing paragraph points at the requirements and interface.
SECTION_POINTER = re.compile(r"^The operation coverage for .* specified below\b", re.DOTALL)


def render_task_markdown(spec: TaskSpec, *, statement_only: bool = False) -> str:
    """The exact model-visible task text."""
    if statement_only:
        paragraphs = spec.problem_statement.strip().split("\n\n")
        kept = [p for p in paragraphs if not SECTION_POINTER.match(p.strip())]
        return "\n\n".join(kept).strip() + "\n"
    parts = [
        spec.problem_statement,
        "## Requirements",
        "\n".join(f"- {r}" for r in spec.requirements),
    ]
    if spec.interface:
        parts.append("## Interface")
        for item in spec.interface:
            parts.append(
                f"### `{item.name}` ({item.kind.replace('_', ' ')})\n\n"
                f"Location: `{item.location}`\n\n{item.description}"
            )
    return "\n\n".join(parts).strip() + "\n"


def task_for(instance: Instance, setting: Setting) -> TaskSpec:
    return instance.issue if setting is Setting.CORRECTNESS else instance.acvp_issue
