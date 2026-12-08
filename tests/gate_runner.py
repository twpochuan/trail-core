"""Negative controls for the public runner's coverage and receipt checks."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("gates", Path(__file__).resolve().parents[1] / "tools/gate_runner.py")
gates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gates)


class GateTests(unittest.TestCase):
    def test_digest_tracks_code_and_ignores_finder_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "lean-toolchain"):
                (root / name).write_bytes(b"seed")
            (root / "src").mkdir()
            source = root / "src/main.rs"
            source.write_bytes(b"first")
            baseline = gates.source_digest(root)
            (source.parent / ".DS_Store").write_bytes(b"desktop metadata")
            self.assertEqual(gates.source_digest(root), baseline)
            source.write_bytes(b"second")
            self.assertNotEqual(gates.source_digest(root), baseline)

    def test_outcomes(self):
        row = dict(stage="format", candidate="a", run="1", status="pass")
        required = ["format", "layers"]
        second = dict(row, stage="layers")
        for label, entries, expected in (
            ("complete", [row, second], "pass"), ("missing", [row], "hold"),
            ("failed", [row, dict(second, status="fail")], "fail"),
            ("foreign source", [row, dict(second, candidate="b")], "fail"),
            ("previous run", [row, dict(second, run="2")], "fail"),
            ("duplicate", [row, row, second], "fail"),
        ):
            with self.subTest(label=label):
                self.assertEqual(expected, gates.evaluate(required, entries, "a", "1"))

    def test_failure_cannot_be_overwritten_with_pass(self):
        def fail():
            raise RuntimeError("planted")
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "run.json"
            actions = {"first": fail, "second": lambda: self.fail("should stop")}
            with self.assertRaisesRegex(RuntimeError, "planted"):
                gates.execute("control", list(actions), actions, "a", report)
            self.assertEqual(json.loads(report.read_text())["status"], "fail")
            with self.assertRaises(FileExistsError):
                gates.execute("control", list(actions), {}, "b", report)

    def test_omitted_implementation_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "run.json"
            with self.assertRaisesRegex(RuntimeError, "Missing required"):
                gates.execute("control", ["a", "b"], {"a": lambda: None}, "a", report)
            self.assertEqual(json.loads(report.read_text())["status"], "hold")


if __name__ == "__main__":
    unittest.main()
