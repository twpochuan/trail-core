"""Exercise optional native reports and the evidence handoff offline."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from native_cases import finish

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import keelume_evidence as evidence


BASE = "a" * 40
TESTED = "b" * 40


class EvidenceCases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.reports = self.root / "native reports"
        self.reports.mkdir()
        self.mapping = self.reports / "map.json"
        env = patch.dict(os.environ, TRAIL_JUNIT_DIR=str(self.reports))
        env.start()
        self.addCleanup(env.stop)

    def tool(self, *args):
        return subprocess.run([sys.executable, "-B", evidence.__file__, *args, TESTED, self.reports],
                              env={**os.environ, "PATH": str(self.root)}, text=True, capture_output=True)

    def batch(self):
        with redirect_stdout(None):
            for suite in evidence.SUITES:
                finish(suite, ["first", "A&B"], ("first", "A&B"))

    def test_only_complete_unique_cases_can_report(self):
        for completed in (["first"], ["first", "first"], ["first", "last", "last"]):
            with self.subTest(completed=completed), self.assertRaises(AssertionError):
                finish("sample", completed, ("first", "last"))
        finish("sample", ["first"], ("first",), report=False)
        self.assertEqual(list(self.reports.iterdir()), [])

    def test_optional_digest_failure_withdraws_xml(self):
        (self.reports / "sample.sha256").touch()
        with redirect_stderr(io.StringIO()) as errors:
            finish("sample", ["first"], ("first",))
        self.assertIn("sample", errors.getvalue())
        self.assertFalse((self.reports / "sample.xml").exists())

    def test_bind_preserves_each_raw_report_digest(self):
        self.batch()
        cases = ElementTree.parse(self.reports / "recovery.xml").findall("testcase")
        self.assertEqual([(c.get("classname"), c.get("name")) for c in cases],
                         [("tests.recovery", "first"), ("tests.recovery", "A&B")])
        result = self.tool("bind")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.mapping.read_bytes())
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["commit_sha"], TESTED)
        expected = []
        for suite, check in evidence.SUITES.items():
            digest = hashlib.sha256((self.reports / f"{suite}.xml").read_bytes()).hexdigest()
            expected.append({"check_id": check, "raw_sha256": digest})
        self.assertCountEqual(data["inputs"], expected)

    def test_bind_rejects_changed_missing_and_extra_reports(self):
        self.batch()
        report = self.reports / "wire.xml"
        original = report.read_bytes()
        report.write_bytes(original + b" ")
        self.assertNotEqual(self.tool("bind").returncode, 0)
        report.write_bytes(original)
        for path in (report, report.with_suffix(".sha256")):
            with self.subTest(missing=path.name):
                saved = path.rename(self.root / path.name)
                self.assertNotEqual(self.tool("bind").returncode, 0)
                saved.rename(path)
        (self.reports / "extra.xml").touch()
        self.assertNotEqual(self.tool("bind").returncode, 0)
        self.assertFalse(self.mapping.exists())

    @unittest.skipUnless(os.name == "posix", "The offline CLI uses a POSIX shell")
    def test_check_passes_only_original_inputs_and_returns_cli_status(self):
        cli = self.root / "keelume"
        cli.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\nexit 17\n", encoding="ascii")
        cli.chmod(0o700)
        for suite in evidence.SUITES:
            (self.reports / f"{suite}.xml").touch()
        # Leave map validation to the CLI. A receiver must never rebuild it from the files.
        original = b'{ "original": true }\n'
        self.mapping.write_bytes(original)
        result = self.tool("check", BASE)
        self.assertEqual(result.returncode, 17, result.stderr)
        expected = ["check", "--base", BASE, "--head", TESTED, "--format", "json",
                    "--evidence-map", str(self.mapping)]
        for suite, check in evidence.SUITES.items():
            expected.extend(["--evidence", f"{check}={self.reports / (suite + '.xml')}"])
        self.assertEqual(result.stdout.splitlines(), expected)
        self.assertEqual(self.mapping.read_bytes(), original)
        self.assertNotIn(self.tool("check", TESTED).returncode, (0, 17))
        extra = self.reports / "extra.txt"
        extra.touch()
        self.assertNotIn(self.tool("check", BASE).returncode, (0, 17))
        extra.unlink()
        self.mapping.unlink()
        self.assertNotIn(self.tool("check", BASE).returncode, (0, 17))


if __name__ == "__main__":
    unittest.main()
