"""Focused commands must not collect unchanged neighbouring tests."""

import json
from pathlib import Path
import shlex
import subprocess
import sys

from pqc_bench.recipes import get_recipe


def test_liboqs_1919_selects_only_pr_mldsa_tests(tmp_path):
    command = get_recipe('open-quantum-safe/liboqs', 'open-quantum-safe__liboqs-1919').test_command
    args = shlex.split(command.split('python3 -m pytest ', 1)[1].replace('\\\n', ''))
    tests = tmp_path / 'tests'
    tests.mkdir()
    source = 'import pytest\n'
    for function in ('keygen', 'gen_deterministic', 'gen_randomized', 'ver'):
        source += (
            '@pytest.mark.parametrize("sig_name", ["ML-DSA-44", "ML-DSA-65", "ML-DSA-87", "UNRELATED"])\n'
            f'def test_acvp_vec_sig_{function}(sig_name):\n    pass\n'
        )
    source += 'def test_acvp_vec_kem_keygen():\n    raise AssertionError("unchanged test must not run")\n'
    (tests / 'test_acvp_vectors.py').write_text(source)
    result = subprocess.run([sys.executable, '-m', 'pytest', *args], cwd=tmp_path,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert '12 passed' in result.stdout
    assert 'UNRELATED' not in result.stdout
    assert 'test_acvp_vec_kem_keygen' not in result.stdout

    # The selected functions must actually be introduced by the frozen PR patch.
    manifest = Path(__file__).resolve().parents[1] / 'instances.jsonl'
    with manifest.open() as handle:
        row = next(r for line in handle for r in [json.loads(line)]
                   if r['instance_id'] == 'open-quantum-safe__liboqs-1919')
    for node in args:
        if '::' in node:
            function = node.split('::', 1)[1].split('[', 1)[0]
            assert f'+def {function}(' in row['test_patch']
