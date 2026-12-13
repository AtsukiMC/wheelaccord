"""Exercise the standalone builder with small offline wheels and an isolated interpreter."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile, ZipInfo

BUILDER = Path(__file__).resolve().parents[1] / "tools" / "build_zipapp.py"
CLI = b"""from importlib.resources import files
import packaging

def main():
    data = files('wheelaccord') / 'assets' / 'example.txt'
    print(packaging.VALUE, data.read_text(encoding='utf-8'))
    return 7
"""


def write_wheel(path: Path, contents: dict[str, bytes], year: int = 2000) -> None:
    with ZipFile(path, "w") as archive:
        for name, data in contents.items():
            archive.writestr(ZipInfo(name, (year, 1, 1, 0, 0, 0)), data)


class ZipappTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project.whl"
        self.dependency = self.root / "dependency.whl"
        self.output = self.root / "wheel accord.pyz"
        self.contents = {
            "wheelaccord/__init__.py": b"",
            "wheelaccord/cli.py": CLI,
            "wheelaccord/assets/example.txt": b"asset",
            "wheelaccord-1.dist-info/METADATA": b"Name: wheelaccord\nVersion: 1\n",
            "wheelaccord-1.dist-info/licenses/LICENSE": b"project license",
            "wheelaccord-1.dist-info/RECORD": b"install record",
            "tests/test_me.py": b"raise RuntimeError()",
        }
        write_wheel(self.project, self.contents)
        write_wheel(
            self.dependency,
            {
                "packaging/__init__.py": b"VALUE = 'bundled'",
                "packaging-1.dist-info/METADATA": (
                    b"Name: packaging\nVersion: 1\nLicense-File: LICENSE.BSD\n"
                ),
                "packaging-1.dist-info/licenses/LICENSE": b"upstream license",
                "packaging-1.dist-info/licenses/LICENSE.BSD": b"upstream attribution",
            },
        )
        # This fake package has a separate pin. The production lock is never changed.
        self.script = self.root / "tools" / BUILDER.name
        self.script.parent.mkdir()
        self.script.write_bytes(BUILDER.read_bytes())
        digest = hashlib.sha256(self.dependency.read_bytes()).hexdigest()
        self.script.with_name("packaging.txt").write_text(
            f"packaging==1 --hash=sha256:{digest}\n", encoding="ascii"
        )

    def run_python(self, *args: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", "-S", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_isolated_runtime_resources_and_licenses(self) -> None:
        build = self.run_python(self.script, self.project, self.dependency, self.output)
        self.assertEqual(build.returncode, 0, build.stderr)
        result = self.run_python(self.output)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(result.stdout.strip(), "bundled asset")
        with ZipFile(self.output) as app:
            self.assertIsNone(app.testzip())
            self.assertEqual(app.namelist(), sorted(app.namelist()))
            self.assertNotIn("tests/test_me.py", app.namelist())
            self.assertNotIn("wheelaccord-1.dist-info/RECORD", app.namelist())
            self.assertEqual(
                app.read("wheelaccord-1.dist-info/licenses/LICENSE"), b"project license"
            )
            self.assertEqual(
                app.read("packaging-1.dist-info/licenses/LICENSE.BSD"), b"upstream attribution"
            )

    def test_paths_timestamps_and_member_order_do_not_affect_bytes(self) -> None:
        build = self.run_python(self.script, self.project, self.dependency, self.output)
        self.assertEqual(build.returncode, 0, build.stderr)
        other = self.root / "other.whl"
        write_wheel(other, dict(reversed(self.contents.items())), year=2020)
        result = self.root / "other.pyz"
        build = self.run_python(self.script, other, self.dependency, result)
        self.assertEqual(build.returncode, 0, build.stderr)
        self.assertEqual(self.output.read_bytes(), result.read_bytes())

    def test_untrusted_dependency_does_not_replace_existing_output(self) -> None:
        self.output.write_bytes(b"old release")
        self.dependency.write_bytes(self.dependency.read_bytes() + b"changed")
        for script in (self.script, BUILDER):
            with self.subTest(script=script):
                build = self.run_python(script, self.project, self.dependency, self.output)
                self.assertNotEqual(build.returncode, 0)
                self.assertIn("SHA-256 mismatch", build.stderr)
                self.assertEqual(self.output.read_bytes(), b"old release")

    def test_bad_project_inputs_are_rejected_without_output(self) -> None:
        for name in (
            "wheelaccord/cli.py",
            "wheelaccord-1.dist-info/licenses/LICENSE",
            "wheelaccord/../bad.py",
        ):
            contents = self.contents.copy()
            if name in contents:
                del contents[name]
            else:
                contents[name] = b""
            with self.subTest(name=name):
                write_wheel(self.project, contents)
                build = self.run_python(self.script, self.project, self.dependency, self.output)
                self.assertNotEqual(build.returncode, 0)
                self.assertIn(name, build.stderr)
                self.assertFalse(self.output.exists())
