"""Validate the offline reproducer's fixtures without depending on uv."""

from __future__ import annotations

import subprocess
import sys
import unittest
from base64 import urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from wheelaccord.compare import compare
from wheelaccord.local import read_wheels

SCRIPT = Path(__file__).resolve().parents[1] / "examples/lock-replay/replay.py"


def fixtures(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--fixtures-only", str(directory)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class ReplayTests(unittest.TestCase):
    def test_generated_release_pair(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "cases"
            result = fixtures(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            for case, status in (("broken", "differ"), ("fixed", "agree")):
                with self.subTest(case=case):
                    wheels = read_wheels([root / case / "dist"])
                    self.assertEqual(len(wheels), 2)
                    report = compare(wheels)
                    self.assertEqual(report.status, status)
                    missing = {
                        (example.environment["sys_platform"], dep.partition("==")[0])
                        for example in report.examples
                        for dep in example.target_only
                    }
                    expected = {("linux", "wa-linux-addon"), ("win32", "wa-win-addon")}
                    self.assertEqual(missing, expected if case == "broken" else set())
                    self.assertFalse((root / case / "uv.lock").exists())

    def test_reproducible_wheels_and_record(self) -> None:
        with TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            for directory in (first, second):
                result = fixtures(directory)
                self.assertEqual(result.returncode, 0, result.stderr)
            files = list(first.rglob("*.whl"))
            self.assertEqual(len(files), 8)
            for wheel in files:
                with self.subTest(wheel=wheel):
                    self.assertEqual(
                        wheel.read_bytes(), (second / wheel.relative_to(first)).read_bytes()
                    )
                    with ZipFile(wheel) as archive:
                        self.assertIsNone(archive.testzip())
                        for info in archive.infolist():
                            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                            self.assertEqual(info.create_system, 3)
                        meta, descriptor, record = archive.namelist()
                        rows = archive.read(record).decode().splitlines()
                        self.assertEqual(rows[-1], f"{record},,")
                        for path, row in zip((meta, descriptor), rows[:-1], strict=True):
                            data = archive.read(path)
                            digest = urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
                            self.assertEqual(row, f"{path},sha256={digest},{len(data)}")

    def test_never_reuses_an_output_directory(self) -> None:
        with TemporaryDirectory() as tmp:
            result = fixtures(Path(tmp))
            self.assertEqual(result.returncode, 2)
            self.assertIn("choose a new output directory", result.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
