"""Validate the offline reproducer's fixtures without depending on uv."""

from __future__ import annotations

import subprocess
import sys
import unittest
from base64 import urlsafe_b64encode
from email.parser import BytesHeaderParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from wheelaccord.compare import compare
from wheelaccord.local import read_wheels

SCRIPT = Path(__file__).resolve().parents[1] / "examples/lock-replay/replay.py"
REPAIR = SCRIPT.with_name("repair_demo.py")


def fixtures(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPT), "--fixtures-only", str(directory)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def repair(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPAIR), "--skip-uv", str(directory)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def requirements(wheel: Path) -> list[str]:
    with ZipFile(wheel) as archive:
        metadata = next(name for name in archive.namelist() if name.endswith("/METADATA"))
        headers = BytesHeaderParser().parsebytes(archive.read(metadata))
        return headers.get_all("Requires-Dist", [])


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

    def test_rebuild_uses_actual_repaired_dependencies(self) -> None:
        with TemporaryDirectory() as tmp:
            cases = Path(tmp) / "replay cases"
            output = cases / "repair"
            generated = fixtures(cases)
            self.assertEqual(generated.returncode, 0, generated.stderr)
            before = {p: p.read_bytes() for p in cases.rglob("*") if p.is_file()}
            result = repair(cases)
            after = {
                p: p.read_bytes()
                for p in cases.rglob("*")
                if p.is_file() and output not in p.parents
            }
            self.assertEqual(before, after)
            if sys.version_info < (3, 11):
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Python 3.11", result.stderr)
                self.assertFalse(output.exists())
                return
            self.assertEqual(result.returncode, 0, result.stderr)

            import tomllib

            original = tomllib.loads((output / "pyproject.toml").read_text(encoding="utf-8"))
            linux = next((cases / "broken/dist").glob("*manylinux*.whl"))
            self.assertEqual(
                original["project"],
                {"name": "wa-kernel", "version": "1.0", "dependencies": requirements(linux)},
            )
            repaired = tomllib.loads((output / "repaired.toml").read_text(encoding="utf-8"))
            declared = repaired["project"]["dependencies"]
            self.assertEqual(len(declared), 2)
            rebuilt = output / "after/dist"
            reference = compare(read_wheels([cases / "fixed/dist"]))
            report = compare(read_wheels([rebuilt]))
            self.assertEqual((report.status, report.wheel_count), ("agree", 2))
            self.assertEqual(report.groups[0].requires_dist, reference.groups[0].requires_dist)
            for wheel in rebuilt.glob("*.whl"):
                self.assertEqual(requirements(wheel), declared)
            self.assertFalse((output / "after/uv.lock").exists())

    def test_repair_refuses_missing_inputs_and_existing_output(self) -> None:
        with TemporaryDirectory() as tmp:
            cases = Path(tmp) / "cases"
            result = repair(cases)
            self.assertEqual(result.returncode, 2)
            self.assertIn("run replay.py first", result.stderr)
            self.assertFalse(cases.exists())
            output = cases / "repair"
            output.mkdir(parents=True)
            original = output / "pyproject.toml"
            original.write_bytes(b"preserved")
            result = repair(cases)
            self.assertEqual(result.returncode, 2)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(original.read_bytes(), b"preserved")

    def test_failed_check_leaves_no_repair_output(self) -> None:
        with TemporaryDirectory() as tmp:
            cases = Path(tmp) / "cases"
            generated = fixtures(cases)
            self.assertEqual(generated.returncode, 0, generated.stderr)
            for wheel in (cases / "fixed/dist").glob("*.whl"):
                (cases / "broken/dist" / wheel.name).write_bytes(wheel.read_bytes())
            result = repair(cases)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("wheelaccord check returned 0, expected 1", result.stderr)
            self.assertFalse((cases / "repair").exists())
