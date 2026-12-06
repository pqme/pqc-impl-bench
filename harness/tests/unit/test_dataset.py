"""Dataset import, loading, task text, spec documents, image refs and task-prompt rendering."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from pqcbench.config import Setting, SpecAccess
from pqcbench.dataset.importer import DatasetImportError, import_dataset
from pqcbench.dataset.issues import IssueError, parse_task, render_task_markdown, task_for
from pqcbench.dataset.loader import DatasetError, load_instances
from pqcbench.dataset.specs import SpecCatalog, SpecMissingError, import_specs, load_spec_map
from pqcbench.images.tags import agent_ref, parse_pinned_ref, slug, task_base_ref
from pqcbench.paths import HARNESS_ROOT, default_layout
from pqcbench.prompts.render import render_task_prompt
from tests.conftest import DIGEST, make_row, task

TEMPLATES = HARNESS_ROOT / "templates" / "prompts"


# --- import -----------------------------------------------------------------------------


def test_import_splits_patches_and_records_provenance(tmp_path: Path, source_jsonl: Path) -> None:
    dest = tmp_path / "instances"
    assert import_dataset(source_jsonl, dest) == ["demo__repo-1"]
    directory = dest / "demo__repo-1"
    metadata = json.loads((directory / "metadata.json").read_text())
    assert not {"patch", "test_patch", "acvp_patch"} & set(metadata)
    assert (directory / "patch.diff").read_text().startswith("diff --git a/x.go")
    assert (directory / "acvp_patch.diff").read_text() == ""
    record = json.loads((dest / "IMPORT.json").read_text())
    assert record["instances"] == ["demo__repo-1"] and len(record["source_sha256"]) == 64
    # Re-import replaces the split atomically and leaves no staging directories behind.
    import_dataset(source_jsonl, dest)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["instances", "instances.jsonl"]


def test_import_rejects_duplicates_and_missing_patches(tmp_path: Path) -> None:
    source = tmp_path / "bad.jsonl"
    source.write_text(json.dumps(make_row()) + "\n" + json.dumps(make_row()) + "\n")
    with pytest.raises(DatasetImportError, match="duplicate"):
        import_dataset(source, tmp_path / "out")
    source.write_text(json.dumps(make_row(patch="")) + "\n")
    with pytest.raises(DatasetImportError, match="patch"):
        import_dataset(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


# --- loader -----------------------------------------------------------------------------


def test_loader_reads_the_new_schema(instance_dir: Path) -> None:
    [instance] = load_instances(instance_dir.parent)
    assert instance.graded_tests == (
        "demo__repo-1::keyGen/TgID_1/TcID_1",
        "demo__repo-1::keyGen/TgID_1/TcID_2",
    )
    assert instance.language == "Go"
    assert instance.grading.mode == "pr_individual_cases"
    assert not instance.has_acvp_patch
    assert instance.issue != instance.acvp_issue
    assert task_for(instance, Setting.CONFORMANCE) is instance.acvp_issue


def _rewrite(instance_dir: Path, **changes: object) -> None:
    path = instance_dir / "metadata.json"
    metadata = json.loads(path.read_text())
    metadata.update(changes)
    path.write_text(json.dumps(metadata))


@pytest.mark.parametrize("curated,detected,expected", [
    ("Pascal", "Markdown", "Pascal"),
    ("Rust", "JSON", "Rust"),
    ("V", "Verilog", "V"),
    (None, "Go", "Go"),
    (None, None, "Unknown"),
])
def test_loader_prefers_curated_task_language(instance_dir, curated, detected, expected):
    _rewrite(instance_dir, primaryLanguage=curated, prPrimaryLanguage=detected)
    [instance] = load_instances(instance_dir.parent)
    assert instance.language == expected


def test_loader_requires_digest_pinned_images(instance_dir: Path) -> None:
    metadata = json.loads((instance_dir / "metadata.json").read_text())
    metadata["pqc_bench"]["execution"]["base_image"] = "ghcr.io/demo/pqc-bench:latest"
    (instance_dir / "metadata.json").write_text(json.dumps(metadata))
    with pytest.raises(DatasetError, match="pinned"):
        load_instances(instance_dir.parent)


def test_loader_rejects_targets_outside_their_category(instance_dir: Path) -> None:
    _rewrite(instance_dir, FAIL_TO_PASS=["demo__repo-1::keyGen/TgID_9/TcID_9"])
    with pytest.raises(DatasetError, match="not in"):
        load_instances(instance_dir.parent)


def test_loader_rejects_unknown_ids(instance_dir: Path) -> None:
    with pytest.raises(DatasetError, match="unknown"):
        load_instances(instance_dir.parent, only=["nope"])


# --- task text --------------------------------------------------------------------------


def test_task_rendering_is_fixed_and_complete() -> None:
    spec = parse_task(task(), "t")
    text = render_task_markdown(spec)
    assert text.startswith("# Add ML-KEM to Demo\n\n## Problem Statement")
    assert "## Requirements\n\n- Sizes match FIPS 203." in text
    assert "### `kem.Scheme` (interface)\n\nLocation: `kem/mlkem/`" in text
    assert "## Not a heading inside a fence" in text  # fenced, so allowed


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda t: t.update(extra="x"), "expected exactly"),
        (lambda t: t.update(requirements=[]), "non-empty"),
        (lambda t: t.update(problem_statement="no title"), "title"),
        (
            lambda t: t.update(
                problem_statement="# T\n\n## Problem Statement\n\nx\n\n## Leakage Audit\n\ny"
            ),
            "unexpected headings",
        ),
        (lambda t: t["interface"][0].pop("kind"), "exactly"),
        (lambda t: t["requirements"].append("Passes TcID_12 of the vectors."), "TcID_12"),
        (lambda t: t["requirements"].append("See FAIL_TO_PASS."), "FAIL_TO_PASS"),
    ],
)
def test_task_validation_fails_closed(mutate: object, message: str) -> None:
    raw = task()
    mutate(raw)  # type: ignore[operator]
    with pytest.raises(IssueError, match=message):
        parse_task(raw, "t")


# --- spec documents ---------------------------------------------------------------------


def test_spec_map_accepts_only_final_fips(tmp_path: Path) -> None:
    path = tmp_path / "map.toml"
    path.write_text('[documents]\n"a__b-1" = ["FIPS-203-ML-KEM-final.pdf"]\n')
    assert load_spec_map(path) == {"a__b-1": ("FIPS-203-ML-KEM-final.pdf",)}
    path.write_text('[documents]\n"a__b-1" = ["FIPS-203-ML-KEM-ipd.pdf"]\n')
    with pytest.raises(ValueError, match="finalized"):
        load_spec_map(path)


def test_spec_import_is_final_only_and_replaces_stale_files(tmp_path: Path) -> None:
    src, md, dest = tmp_path / "src", tmp_path / "md", tmp_path / "dest"
    for directory in (src, md, dest):
        directory.mkdir()
    (src / "FIPS-203-ML-KEM-final.pdf").write_bytes(b"%PDF-final")
    (src / "FIPS-203-ML-KEM-ipd.pdf").write_bytes(b"%PDF-draft")
    (md / "FIPS-203-ML-KEM-final.md").write_text("# FIPS 203")
    (dest / "Kyber-round3-v3.02.pdf").write_bytes(b"old")
    import_specs([src], [md], dest)
    assert sorted(p.name for p in dest.iterdir()) == [
        "FIPS-203-ML-KEM-final.md",
        "FIPS-203-ML-KEM-final.pdf",
        "specs.lock.json",
    ]
    catalog = SpecCatalog.load(dest)
    [doc] = catalog.resolve(["FIPS-203-ML-KEM-final.pdf"])
    assert doc.doc_id == "FIPS-203-ML-KEM-final"
    assert catalog.verify() == []
    with pytest.raises(SpecMissingError):
        catalog.resolve(["FIPS-204-ML-DSA-final.pdf"])


# --- images -----------------------------------------------------------------------------


def test_pinned_image_refs_and_local_tags() -> None:
    ref = parse_pinned_ref(f"ghcr.io/x/pqc-bench:demo-tag@{DIGEST}")
    assert (ref.repository, ref.tag, ref.digest) == ("ghcr.io/x/pqc-bench", "demo-tag", DIGEST)
    assert ref.pinned == f"ghcr.io/x/pqc-bench@{DIGEST}"
    with pytest.raises(ValueError):
        parse_pinned_ref("ghcr.io/x/pqc-bench:demo-tag")
    assert slug("Xor-el__CryptoLib4Pascal-115") == "xor-el__cryptolib4pascal-115"
    assert task_base_ref("a__b-1", DIGEST, "c" * 64) == "pqcbench/task:a__b-1-abababababab-cccccccc"
    assert agent_ref("a__b-1", DIGEST, "c" * 64, "1.22.1").endswith("-oh1.22.1")


# --- task prompt ------------------------------------------------------------------------


def test_task_prompt_uses_the_setting_task_and_hides_the_repo(instance_dir: Path) -> None:
    [instance] = load_instances(instance_dir.parent)
    texts = {}
    for setting in Setting:
        texts[setting] = render_task_prompt(
            TEMPLATES,
            setting=setting,
            instance=instance,
            task=task_for(instance, setting),
            spec_docs=(),
            spec_access=SpecAccess.RAG,
        ).text
        assert instance.repo not in texts[setting]
        assert "Go codebase" in texts[setting] and "spec_search" in texts[setting]
    assert "section 7.3" in texts[Setting.CONFORMANCE]
    assert "section 7.3" not in texts[Setting.CORRECTNESS]


def test_statement_only_prompts_drop_requirements_and_interface(instance_dir: Path) -> None:
    from pqcbench.config import RetrievalConfig, TaskDetail
    from pqcbench.prompts.render import render_system_prompt

    [instance] = load_instances(instance_dir.parent)
    task = task_for(instance, Setting.CONFORMANCE)
    text = render_task_prompt(
        TEMPLATES, setting=Setting.CONFORMANCE, instance=instance, task=task, spec_docs=(),
        spec_access=SpecAccess.RAG, task_detail=TaskDetail.STATEMENT,
    ).text  # fmt: skip
    assert task.problem_statement.strip() in text
    assert "## Requirements" not in text and "## Interface" not in text
    assert "interface the task defines" not in text and "public API" in text
    system = render_system_prompt(
        TEMPLATES, setting=Setting.CONFORMANCE, spec_access=SpecAccess.RAG,
        retrieval=RetrievalConfig(), task_detail=TaskDetail.STATEMENT,
    ).text  # fmt: skip
    assert "task's interface" not in system and "interface the task defines" not in system


def test_statement_only_drops_the_pointer_to_the_omitted_sections() -> None:
    raw = task()
    raw["problem_statement"] += (
        "\n\nThe operation coverage for ML-KEM also includes the deterministic inputs specified"
        " below, so callers can reproduce standard results. Preserve these interfaces."
    )
    spec = parse_task(raw, where="test")
    text = render_task_markdown(spec, statement_only=True)
    assert "specified below" not in text and "Implement ML-KEM." in text
    assert "specified below" in render_task_markdown(spec)


# --- real data --------------------------------------------------------------------------


@pytest.mark.data
def test_real_statement_only_tasks_do_not_point_at_omitted_sections() -> None:
    for instance in load_instances(default_layout().instances_dir):
        text = render_task_markdown(instance.acvp_issue, statement_only=True)
        assert "specified below" not in text and "## Interface" not in text


@pytest.mark.data
def test_real_dataset_loads_and_is_fully_mapped() -> None:
    layout = default_layout()
    instances = load_instances(layout.instances_dir)
    assert len(instances) == 15
    spec_map = load_spec_map(layout.spec_map_file)
    assert set(spec_map) == {i.instance_id for i in instances}
    for instance in instances:
        assert instance.pass_to_pass == ()
        assert all(t.startswith(instance.instance_id + "::") for t in instance.fail_to_pass)
        image = instance.execution.base_image
        if image.startswith("sha256:"):
            assert re.fullmatch(r"sha256:[0-9a-f]{64}", image)
        else:
            parse_pinned_ref(image)
        text = render_task_markdown(instance.issue) + render_task_markdown(instance.acvp_issue)
        for name in spec_map[instance.instance_id]:
            algorithm = {"203": "ML-KEM", "204": "ML-DSA", "205": "SLH-DSA"}[name[5:8]]
            assert algorithm in text, (instance.instance_id, name)


# --- viewer -----------------------------------------------------------------------------


def test_viewer_embeds_data_safely(tmp_path: Path) -> None:
    from pqcbench.report.viewer import build_viewer

    hostile = make_row(pr_body="</script><script>alert(1)</script>")
    source = tmp_path / "instances.jsonl"
    source.write_text(json.dumps(hostile) + "\n")
    import_dataset(source, tmp_path / "instances")
    out = tmp_path / "viewer.html"
    assert (
        build_viewer(tmp_path / "instances", {"demo__repo-1": ("FIPS-203-ML-KEM-final.pdf",)}, out)
        == 1
    )
    html = out.read_text()
    assert "__DATA__" not in html
    assert "</script><script>alert(1)" not in html  # escaped as <\/script>
    payload = html.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[
        0
    ]
    [instance] = json.loads(payload.replace("<\\/", "</"))
    assert instance["groups"] == [["keyGen/TgID_1", 2]]
    assert instance["spec_docs"] == ["FIPS-203-ML-KEM-final.pdf"]
    assert set(instance["tasks"]) == {"correctness", "conformance"}


def test_default_spec_import_uses_bundled_replication_inputs(tmp_path, monkeypatch):
    """A fresh import must work after removing the legacy inference directory."""
    from types import SimpleNamespace
    from pqcbench.cli import main as cli
    from pqcbench.dataset.specs import SpecCatalog

    monkeypatch.setattr(cli, 'default_layout', lambda: SimpleNamespace(specs_root=tmp_path))
    cli.specs_import(pdf_dir=[], markdown_dir=[])
    expected = json.loads((cli.REPO_ROOT / 'harness/specs/specs.lock.json').read_text())['documents']
    actual = SpecCatalog.load(tmp_path)
    assert set(actual.docs) == set(expected)
    assert actual.verify() == []
    for name, doc in actual.docs.items():
        assert doc.pdf_sha256 == expected[name]['pdf_sha256']
        assert doc.markdown_sha256 == expected[name]['markdown_sha256']
