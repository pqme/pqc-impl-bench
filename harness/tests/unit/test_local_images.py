"""Locally rebuilt images must be content-pinned and survive experiment cleanup."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pqcbench.dataset.loader import load_instances
from pqcbench.grading.pr_cases import EvaluatorError, ensure_image
from pqcbench.images.task_image import TaskImage
from pqcbench.orchestrate.stages import DockerStages
from pqcbench.orchestrate.timing import Timings

LOCAL = 'sha256:' + 'a' * 64


def test_import_accepts_local_content_id(instance_dir):
    import json
    path = instance_dir / 'metadata.json'
    row = json.loads(path.read_text())
    row['pqc_bench']['execution']['base_image'] = LOCAL
    path.write_text(json.dumps(row))
    assert load_instances(instance_dir.parent)[0].execution.base_image == LOCAL


def test_missing_local_image_never_attempts_registry_pull(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=1, stdout=''))
    monkeypatch.setattr('pqcbench.grading.pr_cases.subprocess.run', run)
    with pytest.raises(EvaluatorError, match='rebuild'):
        ensure_image(LOCAL, LOCAL)
    assert len(run.call_args_list) == 1
    assert run.call_args.args[0][:3] == ['docker', 'image', 'inspect']


def test_local_image_must_match_reference(monkeypatch):
    run = Mock()
    monkeypatch.setattr('pqcbench.grading.pr_cases.subprocess.run', run)
    with pytest.raises(EvaluatorError, match='differs'):
        ensure_image(LOCAL, 'sha256:' + 'b' * 64)
    run.assert_not_called()


def test_local_image_found_without_pull(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout=LOCAL + '\n'))
    monkeypatch.setattr('pqcbench.grading.pr_cases.subprocess.run', run)
    assert ensure_image(LOCAL, LOCAL) == LOCAL
    assert len(run.call_args_list) == 1


@pytest.mark.parametrize('local', [True, False])
def test_cleanup_preserves_locally_built_base(monkeypatch, instance_dir, tmp_path, local):
    instance = load_instances(instance_dir.parent)[0]
    if local:
        instance = replace(instance, execution=replace(instance.execution, base_image=LOCAL))
    stages = DockerStages(evaluator=None, grading_root=tmp_path)
    stages._images[instance.instance_id] = TaskImage('task', 'derived', LOCAL)
    cleanup = Mock()
    monkeypatch.setattr('pqcbench.orchestrate.stages.cleanup_instance', cleanup)
    stages.cleanup(instance, Timings())
    cleanup.assert_called_once_with(instance.instance_id, [] if local else [LOCAL])
