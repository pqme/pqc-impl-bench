"""Load the exact issue sections that inference presents to a model."""

from __future__ import annotations

from pathlib import Path
import re


BENCH_ROOT = Path(__file__).resolve().parent.parent
ISSUES_DIR = BENCH_ROOT / "issues"
ENFORCEMENT_VALUE = "inference-loader"


def _issue_path(instance_id: str, issues_dir: Path) -> Path:
    """Resolve one issue filename without allowing path traversal."""
    if not instance_id or Path(instance_id).name != instance_id:
        raise ValueError(f"invalid issue instance_id: {instance_id!r}")
    return issues_dir / f"{instance_id}.md"


def load_model_visible_issue(
    instance_id: str, issues_dir: Path = ISSUES_DIR
) -> str | None:
    """Return an explicitly enforced issue's allowlisted model-visible text.

    ``None`` means the issue is absent or has not opted into inference-loader
    enforcement. Malformed opted-in metadata raises ``ValueError`` so inference
    and ACVP cannot silently disagree about what the model sees.
    """
    path = _issue_path(instance_id, issues_dir)
    if not path.is_file():
        return None

    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None
    frontmatter_end = text.find("\n---\n", 4)
    if frontmatter_end < 0:
        return None

    frontmatter = text[4:frontmatter_end]
    enforcement = re.search(
        r"(?m)^model_visible_enforcement:\s*([^\n#]+?)\s*$", frontmatter
    )
    if enforcement is None or enforcement.group(1) != ENFORCEMENT_VALUE:
        return None

    allowlist = re.search(
        r"(?m)^model_visible_sections:\s*\[([^\]]*)\]\s*$", frontmatter
    )
    if allowlist is None:
        raise ValueError(f"{path}: enforced issue has no model_visible_sections")
    wanted = [name.strip() for name in allowlist.group(1).split(",") if name.strip()]
    if not wanted:
        raise ValueError(f"{path}: model_visible_sections is empty")

    body = text[frontmatter_end + len("\n---\n"):].strip()
    private_divider = body.find("\n---\n")
    if private_divider >= 0:
        body = body[:private_divider].strip()
    headings = list(re.finditer(r"(?m)^## ([^\n]+)\s*$", body))
    sections: dict[str, str] = {}
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        sections[heading.group(1)] = body[heading.start():end].strip()

    missing = [name for name in wanted if name not in sections]
    if missing:
        raise ValueError(f"{path}: missing model-visible sections: {', '.join(missing)}")

    title = re.search(r"(?m)^# [^\n]+$", body)
    visible = [title.group(0)] if title is not None else []
    visible.extend(sections[name] for name in wanted)
    return "\n\n".join(visible)


def require_prompt_contract(
    instance_id: str, issues_dir: Path = ISSUES_DIR
) -> str:
    """Return a verified prompt contract or raise with a configuration reason."""
    path = _issue_path(instance_id, issues_dir)
    visible = load_model_visible_issue(instance_id, issues_dir)
    if visible is None:
        raise ValueError(
            f"{path}: prompt contract is not enforced with "
            f"model_visible_enforcement: {ENFORCEMENT_VALUE}"
        )
    if not re.search(r"(?m)^## Interface\s*$", visible):
        raise ValueError(
            f"{path}: prompt contract requires Interface in model_visible_sections"
        )

    raw = path.read_text(encoding="utf-8")
    declared = re.search(r"(?m)^instance_id:\s*([^\n#]+?)\s*$", raw)
    if declared is None or declared.group(1) != instance_id:
        actual = declared.group(1) if declared is not None else "(missing)"
        raise ValueError(
            f"{path}: frontmatter instance_id is {actual!r}, expected {instance_id!r}"
        )
    return visible


def load_issue_fields(
    instance_id: str, issues_dir: Path = ISSUES_DIR
) -> dict | None:
    """Extract the three published task fields from the enforced issue only."""
    visible = load_model_visible_issue(instance_id, issues_dir)
    if visible is None:
        return None
    visible = require_prompt_contract(instance_id, issues_dir)
    headings = list(re.finditer(r"(?m)^## ([^\n]+)$", visible))
    if [h.group(1) for h in headings] != ["Problem Statement", "Requirements", "Interface"]:
        raise ValueError(f"{instance_id}: expected Problem Statement, Requirements, Interface")
    _, requirements, interface = headings
    statement = visible[:requirements.start()].strip()
    requirement_text = visible[requirements.end():interface.start()].strip()
    items = list(re.finditer(r"(?m)^- ", requirement_text))
    if not items or items[0].start() != 0:
        raise ValueError(f"{instance_id}: Requirements must contain a bullet list")
    requirement_list = [
        requirement_text[item.end():items[i + 1].start() if i + 1 < len(items)
                         else len(requirement_text)].strip()
        for i, item in enumerate(items)
    ]
    interface_text = visible[interface.end():].strip()
    entries = list(re.finditer(r"(?m)^### ([^\n]+)\n\nKind: ([^\n]+)\nLocation: ([^\n]+)\n\n", interface_text))
    if not entries or entries[0].start() != 0:
        raise ValueError(f"{instance_id}: Interface entries require name, Kind and Location")
    interfaces = [
        {
            "name": entry.group(1),
            "kind": entry.group(2),
            "location": entry.group(3),
            "description": interface_text[
                entry.end():entries[i + 1].start() if i + 1 < len(entries)
                else len(interface_text)
            ].strip(),
        }
        for i, entry in enumerate(entries)
    ]
    fields = {"problem_statement": statement, "requirements": requirement_list,
              "interface": interfaces}
    render_issue_fields(fields)  # Validate the same schema inference consumes.
    return fields


def render_issue_fields(row: dict) -> str:
    """Render a self-contained task without evaluation or annotator metadata."""
    if not isinstance(row, dict):
        raise ValueError("issue must be an object")
    statement = row.get("problem_statement")
    requirements = row.get("requirements")
    interfaces = row.get("interface")
    if not isinstance(statement, str) or not statement.strip():
        raise ValueError("problem_statement must be nonempty text")
    if not isinstance(requirements, list) or not requirements or any(
        not isinstance(item, str) or not item.strip() for item in requirements
    ):
        raise ValueError("requirements must be a nonempty list of strings")
    if not isinstance(interfaces, list) or not interfaces:
        raise ValueError("interface must be a nonempty list of API objects")
    rendered = []
    for item in interfaces:
        if not isinstance(item, dict) or set(item) != {"name", "kind", "location", "description"} or any(
            not isinstance(value, str) or not value.strip() for value in item.values()
        ):
            raise ValueError("interface entries require name, kind, location and description text")
        rendered.append(
            f"### {item['name']}\n\nKind: {item['kind']}\n"
            f"Location: {item['location']}\n\n{item['description']}"
        )
    return (
        statement.strip() + "\n\n## Requirements\n\n"
        + "\n\n".join(f"- {item}" for item in requirements)
        + "\n\n## Interface\n\n" + "\n\n".join(rendered)
    )


def sync_issue_fields(manifest: Path, issues_dir: Path = ISSUES_DIR) -> int:
    """Refresh the nested issue atomically; remove legacy flat task fields."""
    import json
    import tempfile

    count = 0
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=manifest.parent, delete=False
    ) as output:
        temporary = Path(output.name)
        try:
            with manifest.open(encoding="utf-8") as source:
                for line in source:
                    if not line.strip():
                        output.write(line)
                        continue
                    row = json.loads(line)
                    if "_pqc_bench_artifact" in row:
                        raise ValueError("Restore a compact manifest before updating task fields")
                    fields = load_issue_fields(row["instance_id"], issues_dir)
                    if fields is None:
                        raise ValueError(f"{row['instance_id']}: no enforced issue to publish")
                    row["issue"] = fields
                    for key in fields:
                        row.pop(key, None)
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
                    count += 1
            output.close()
            temporary.replace(manifest)
        finally:
            temporary.unlink(missing_ok=True)
    return count


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Sync reviewed issue fields into JSONL manifests.")
    parser.add_argument("manifests", type=Path, nargs="+")
    args = parser.parse_args()
    for manifest in args.manifests:
        print(f"{manifest}: updated {sync_issue_fields(manifest)} instances")


if __name__ == "__main__":
    main()
