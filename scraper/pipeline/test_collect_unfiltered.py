"""Offline orchestration checks; no GitHub requests or live data changes."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "collector", Path(__file__).with_name("collect_unfiltered.py")
)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data = Path(self.temporary.name)
        self.calls = []
        collector.STOP = False
        collector.CHILD = None

    def fake_process(self, command, **_kwargs):
        self.calls.append(command)
        flags = dict(arg[2:].split("=", 1) for arg in command if arg.startswith("--") and "=" in arg)
        output = Path(flags["out"])
        if any(arg.endswith("search_prs.ts") for arg in command):
            output.write_text('{"repo":"raw/project","number":1}\n')
            Path(str(output) + ".state.json").write_text('{"chunkProgress":{}}')
        else:
            output.write_text(Path(flags["in"]).read_text())
        class Finished:
            returncode = 0
            def poll(self):
                return 0
        return Finished()

    def run_collector(self, *args):
        with patch("sys.argv", ["collector", "--data-dir", str(self.data), *args]), \
             patch.object(collector.shutil, "which", return_value="fake-deno"), \
             patch.object(collector.subprocess, "Popen", side_effect=self.fake_process), \
             patch.object(collector.signal, "signal"), contextlib.redirect_stdout(io.StringIO()):
            return collector.main()

    def test_search_stops_before_enrichment_and_resume_stays_stopped(self):
        # Old all-candidate batch manifests must not trigger enrichment.
        run = self.data / "unfiltered"
        run.mkdir()
        (run / "batches.json").write_text('[{"input":"old.jsonl","rows":100}]')
        self.assertEqual(self.run_collector("--refresh-since=2026-05-20"), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(any(arg.endswith("search_prs.ts") for arg in self.calls[0]))
        self.assertEqual(json.loads((run / "status.json").read_text())["status"], "awaiting_selection")
        self.assertEqual(self.run_collector("--refresh-since=2026-05-20"), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse((self.data / "selected").exists())

    def test_selected_only_keeps_issue_free_rows_and_resumes_separately(self):
        raw = self.data / "pqc_candidates.jsonl"
        raw.write_text('{"repo":"excluded/project","number":999}\n')
        selection = self.data / "selection.jsonl"
        rows = [{"repo":"pqc/project","number":1,"linkedIssues":[],"linkedIssueCount":0},
                {"repo":"pqc/project","number":2}]
        selection.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.assertEqual(self.run_collector("--enrich-input", str(selection), "--batch-size=1"), 0)
        self.assertEqual(len(self.calls), 4)
        self.assertFalse(any("search_prs.ts" in ' '.join(call) for call in self.calls))
        status = json.loads((self.data / "unfiltered/status.json").read_text())
        first_output = Path(status["output_dir"])
        for kind in ("patches", "issues"):
            saved = [json.loads(line) for file in sorted((first_output / kind).glob("*.jsonl"))
                     for line in file.read_text().splitlines()]
            self.assertEqual(saved, rows)
        self.assertEqual(self.run_collector("--enrich-input", str(selection)), 0)
        self.assertEqual(len(self.calls), 4)
        selection.write_text(json.dumps({"repo":"pqc/other","number":3}) + '\n')
        self.assertEqual(self.run_collector("--enrich-input", str(selection)), 0)
        self.assertEqual(len(self.calls), 6)
        status = json.loads((self.data / "unfiltered/status.json").read_text())
        self.assertNotEqual(Path(status["output_dir"]), first_output)
        self.assertEqual(json.loads(raw.read_text())["number"], 999)

    def test_invalid_selection_never_starts_network_collection(self):
        selection = self.data / "selection.jsonl"
        selection.write_text('{}\n')
        with self.assertRaises(ValueError):
            self.run_collector("--enrich-input", str(selection))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
