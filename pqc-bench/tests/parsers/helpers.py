"""The phase-log shape every parser test builds its input from."""

from __future__ import annotations


def phase_log(code: int, body: str = "") -> str:
    """A phase log in run_phase's format: exit_code header + captured output."""
    return f"=== exit_code: {code}\n=== stdout ===\n{body}\n=== stderr ===\n\n"
