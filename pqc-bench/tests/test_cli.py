"""The unified command preserves each legacy command's own options."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from pqc_bench.cli import COMMANDS, main

BENCH = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("command", list(COMMANDS))
def test_every_command_help_works_from_another_directory(tmp_path, command):
    result = subprocess.run(
        [sys.executable, "-m", "pqc_bench", command, "--help"],
        cwd=tmp_path,
        env=dict(os.environ, PYTHONPATH=str(BENCH)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage:" in result.stdout


def test_unknown_command_fails_and_dispatch_restores_arguments(monkeypatch):
    with pytest.raises(SystemExit) as exc:
        main(["unknown"])
    assert exc.value.code == 2
    before = sys.argv
    with pytest.raises(SystemExit) as exc:
        main(["export", "--help"])
    assert exc.value.code == 0
    assert sys.argv is before
