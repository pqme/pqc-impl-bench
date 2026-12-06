"""Building the install/build/run command line."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import (
    STRONG,
    Driver,
)
class CommandTests(unittest.TestCase):
    def _driver(self, build: str = "make driver") -> Driver:
        return Driver(
            repo="acme/lib", algorithm="ML-KEM-keyGen-FIPS203",
            source="s.go", dest="/repo/d.go", build=build,
            run="/tmp/driver {prompt}", interface_stability=STRONG,
        )

    def test_prompt_is_substituted(self) -> None:
        command = self._driver().command("/acvp/vectors/X/prompt.json")
        self.assertIn("/acvp/vectors/X/prompt.json", command)
        self.assertNotIn("{prompt}", command)

    def test_build_precedes_run(self) -> None:
        self.assertEqual(
            self._driver().command("/p.json"), "make driver && /tmp/driver /p.json"
        )

    def test_interpreted_languages_need_no_build_step(self) -> None:
        self.assertEqual(self._driver(build="").command("/p.json"), "/tmp/driver /p.json")
