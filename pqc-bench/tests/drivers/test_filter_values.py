"""Group filters with non-string values."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import (
    MISSING_GROUP_ATTRIBUTE,
    get_driver,
)
class NonStringFilterValueTests(unittest.TestCase):
    """group_filter values are not always strings.

    ML-DSA scoping uses a boolean externalMu plus an explicit marker for
    attributes absent from a different group shape. Both must round-trip.
    """

    def test_boolean_filter_values_load(self) -> None:
        driver = get_driver("cloudflare/circl", "ML-DSA-sigGen-FIPS204")
        self.assertEqual(
            driver.group_filter["externalMu"],
            (False, MISSING_GROUP_ATTRIBUTE),
        )

    def test_describe_renders_non_string_filter_values(self) -> None:
        from pqc_bench.acvp import cli
        from pqc_bench.acvp.outcomes import ConformanceReport, RunStatus

        report = ConformanceReport(
            instance_id="acme__lib-1", algorithm="ML-DSA-sigGen-FIPS204",
            image="x", status=RunStatus.COMPLETED, total=45, passed=45,
            published_cases=360, excluded_cases=315,
            scope_filter={
                "externalMu": [False, MISSING_GROUP_ATTRIBUTE],
                "preHash": ["pure", MISSING_GROUP_ATTRIBUTE],
            },
        )
        line = cli.describe(report)
        self.assertIn("externalMu=False/<missing>", line)
