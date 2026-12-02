from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from log_pressure import Snapshot, assess, capture

ROOT = Path(__file__).resolve().parent
BEFORE = Snapshot(1_700_000_000, 1, 42, 1000, 60_000)
AFTER = Snapshot(1_700_000_060, 1, 42, 3000, 12_000)


class AssessmentTests(unittest.TestCase):
    def test_projects_exhaustion_from_observed_growth(self):
        result = assess(BEFORE, AFTER, 1000, 360)
        self.assertEqual(result["status"], "watch")
        self.assertEqual(result["log_growth_bytes"], 2000)
        self.assertEqual(result["projected_seconds_remaining"], 360)

    def test_low_disk_space_still_alerts_after_rotation(self):
        result = assess(BEFORE, replace(AFTER, inode=43, free_bytes=1000), 1000, 360)
        self.assertEqual((result["status"], result["observation"]), ("critical", "log_changed"))
        self.assertIsNone(result["projected_seconds_remaining"])

    def test_requires_new_baseline_after_rotation_or_truncation(self):
        for after in (replace(AFTER, inode=43), replace(AFTER, size_bytes=10)):
            with self.subTest(after=after):
                result = assess(BEFORE, after, 1000, 360)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["log_growth_bytes"])

    def test_steady_file_has_no_exhaustion_estimate(self):
        result = assess(BEFORE, replace(AFTER, size_bytes=1000), 1000, 360)
        self.assertEqual(result["status"], "healthy")
        self.assertIsNone(result["projected_seconds_remaining"])

    def test_rejects_invalid_interval(self):
        for timestamp in (BEFORE.captured_at, BEFORE.captured_at - 1, BEFORE.captured_at + 86_401):
            with self.subTest(timestamp=timestamp), self.assertRaisesRegex(ValueError, "chronological"):
                assess(BEFORE, replace(AFTER, captured_at=timestamp), 1000, 360)


class IntegrationTests(unittest.TestCase):
    def test_capture_uses_actual_file_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "sample.log"
            log.write_bytes(b"sample line\n")
            sample = capture(log)
            self.assertEqual(sample.size_bytes, 12)
            self.assertGreater(sample.inode, 0)
            self.assertGreaterEqual(sample.free_bytes, 0)
            with self.assertRaisesRegex(ValueError, "regular file"):
                capture(Path(folder))

    def test_cli_returns_json_for_synthetic_snapshots(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "log_pressure.py"), "assess",
             str(ROOT / "examples/before.json"), str(ROOT / "examples/after.json")],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["reason"], "projected_space_exhaustion")

    def test_cli_rejects_invalid_snapshot_without_success_output(self):
        with tempfile.TemporaryDirectory() as folder:
            invalid = Path(folder) / "invalid.json"
            invalid.write_text('{"captured_at": true}', encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "log_pressure.py"), "assess",
                 str(invalid), str(ROOT / "examples/after.json")],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("Invalid snapshot", result.stderr)


if __name__ == "__main__":
    unittest.main()
