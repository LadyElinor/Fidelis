"""Run the original evidence regressions and exercise the project command."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from decision_review import EvidenceTests, example, review

__all__ = ["EvidenceTests", "CommandTests"]


class CommandTests(unittest.TestCase):
    def invoke(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "case.json"
            path.write_text(text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, *['cli.py', '--review'], str(path)],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
                timeout=30,
            )

    def test_project_command(self):
        packet = example()
        packet["receipt"] = [5, 6]
        result = self.invoke(json.dumps(packet))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), review(packet))

    def test_ambiguous_input_refused(self):
        result = self.invoke('{"claims": {},' + json.dumps(example())[1:])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Duplicate field", result.stderr)

    def test_council_exports_unresolved_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "packet.json"
            path.write_text(json.dumps(example()), encoding="utf-8")
            base = Path(tmp) / "report"
            subprocess.run([sys.executable, "cli.py", "Should we launch?",
                            "--review", str(path), "--output", str(base)],
                           cwd=Path(__file__).resolve().parents[1], check=True,
                           capture_output=True)
            record = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(record["decision_review"], review(example()))
            self.assertIn("unresolved", base.with_suffix(".md").read_text(encoding="utf-8"))
