"""Focused tests for the Botan ACVP orchestration logic."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


DRIVER_PATH = (
    Path(__file__).resolve().parents[1]
    / "acvp/drivers/randombit/botan/ml_kem_acvp.py"
)
SPEC = importlib.util.spec_from_file_location("botan_ml_kem_acvp", DRIVER_PATH)
assert SPEC is not None and SPEC.loader is not None
DRIVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DRIVER)


class FakeHelper:
    def __init__(self, availability: dict[str, bool]):
        self.availability = availability

    def ask(self, operation: str, parameter_set: str) -> list[str]:
        if operation != "AVAIL":
            raise AssertionError(f"unexpected operation {operation}")
        return ["1" if self.availability[parameter_set] else "0"]

    def close(self) -> None:
        pass


class ParameterAvailabilityTests(unittest.TestCase):
    PROMPT = {
        "testGroups": [
            {"parameterSet": "ML-KEM-512"},
            {"parameterSet": "ML-KEM-768"},
            {"parameterSet": "ML-KEM-1024"},
        ]
    }

    def test_all_parameter_sets_are_required(self) -> None:
        helper = FakeHelper({
            "ML-KEM-512": True,
            "ML-KEM-768": False,
            "ML-KEM-1024": True,
        })

        self.assertEqual(
            ["ML-KEM-768"],
            DRIVER.unavailable_parameter_sets(helper, self.PROMPT),
        )

    def test_partial_availability_emits_clean_not_run_result(self) -> None:
        helper = FakeHelper({
            "ML-KEM-512": True,
            "ML-KEM-768": False,
            "ML-KEM-1024": True,
        })
        prompt = {"vsId": 1, **self.PROMPT}
        with tempfile.TemporaryDirectory() as tmp:
            prompt_path = Path(tmp) / "prompt.json"
            prompt_path.write_text(json.dumps(prompt), encoding="utf-8")
            stdout = io.StringIO()
            with (
                mock.patch.object(DRIVER, "Helper", return_value=helper),
                mock.patch.object(
                    DRIVER.sys, "argv", ["ml_kem_acvp.py", str(prompt_path), "helper"]
                ),
                contextlib.redirect_stdout(stdout),
                self.assertRaises(SystemExit) as stopped,
            ):
                DRIVER.main()

        self.assertEqual(0, stopped.exception.code)
        result = json.loads(stdout.getvalue())
        self.assertEqual("NOT_RUN", result["acvpStatus"])
        self.assertIn("ML-KEM-768", result["reason"])

    def test_fully_available_build_has_no_missing_parameter_sets(self) -> None:
        helper = FakeHelper({
            "ML-KEM-512": True,
            "ML-KEM-768": True,
            "ML-KEM-1024": True,
        })

        self.assertEqual(
            [], DRIVER.unavailable_parameter_sets(helper, self.PROMPT)
        )


if __name__ == "__main__":
    unittest.main()
