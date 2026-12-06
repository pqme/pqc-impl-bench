"""Driver documentation points at retained coverage records."""

from __future__ import annotations

import re
import json
import unittest

from pqc_bench.acvp.drivers import (
    DRIVERS_DIR,
    load_drivers,
)
class FindingsPointerTests(unittest.TestCase):
    """Coverage pointers must resolve and identify a retained instance record."""

    _POINTER = re.compile(r"findings/([^\s]+?\.(?:json|md))")

    def test_referenced_findings_files_exist(self) -> None:
        findings_dir = DRIVERS_DIR.parent / "findings"
        for (repo, algorithm), driver in load_drivers().items():
            for note in (
                driver.scope_note,
                driver.interface_note,
                driver.unsupported_reason,
            ):
                for name in self._POINTER.findall(note):
                    with self.subTest(repo=repo, algorithm=algorithm, doc=name):
                        self.assertEqual(name, "coverage.json")
                        rows = json.loads((findings_dir / name).read_text())["rows"]
                        self.assertIn(driver.interface_issue, {row["instance_id"] for row in rows})
                        self.assertTrue(
                            (findings_dir / name).is_file(),
                            f"{repo}/{algorithm} references findings/{name}, "
                            "which does not exist",
                        )

    def test_notes_stay_short_enough_to_read(self) -> None:
        # Evidence belongs in findings/; the TOML keeps a pointer. This is the
        # guard against prose creeping back into the data files.
        for (repo, algorithm), driver in load_drivers().items():
            for field, note in (
                ("interface_note", driver.interface_note),
                ("scope_note", driver.scope_note),
                ("unsupported_reason", driver.unsupported_reason),
            ):
                with self.subTest(repo=repo, algorithm=algorithm, field=field):
                    self.assertLessEqual(
                        len(note), 200,
                        f"{repo}/{algorithm} {field} is {len(note)} chars; move "
                        "the detail into acvp/findings/ and leave a pointer",
                    )
