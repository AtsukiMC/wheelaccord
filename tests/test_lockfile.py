"""Exercise uv.lock selection, privacy and reporting without contacting PyPI."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wheelaccord import lockfile
from wheelaccord.cli import main
from wheelaccord.compare import compare
from wheelaccord.model import Artifact, InputError
from wheelaccord.render import lock_report

from .test_pypi import CONTENT, FILENAME, ORIGIN, OTHER, index, wheel

HASH = "ab" * 32
SOURCE = 'source = { registry = "https://pypi.org/simple" }'
HEADER = "version = 1\nrevision = 5\n"
EXCLUDED = """
[[package]]
name = "private-name"
source = { registry = "https://demo:example@test.invalid/simple" }

[[package]]
name = "unpublished"
source = { editable = "." }

[[package]]
name = "single"
version = "1"
source = { registry = "https://pypi.org/simple/" }
wheels = [{url = "not-used"}]

[[package]]
name = "source-only"
version = "1"
source = { registry = "https://pypi.org/simple" }
"""


def package(name: str = "demo_pkg", version: str = "1.0.0") -> str:
    def record(filename: str) -> str:
        path = filename.replace("demo_pkg", name).replace("1.0.0", version)
        return f'{{ url = "{ORIGIN}{path}", hash = "sha256:{HASH}" }}'

    return (
        f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n{SOURCE}\n'
        f"wheels = [{record(FILENAME)}, {record(OTHER)}]\n"
    )


class _LockFixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock = Path(tmp.name) / "uv.lock"
        self.lock.write_text(HEADER + package() + EXCLUDED, encoding="utf-8")
        block = patch(
            "wheelaccord.pypi.HTTPSConnection", side_effect=AssertionError("live request")
        )
        self.addCleanup(block.stop)
        self.network = block.start()

    def invoke(self, *args: str) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["lock", str(self.lock), *args])
        return code, out.getvalue(), err.getvalue()


class LockTests(_LockFixture):
    def test_preview_or_fetch_required(self) -> None:
        for options in ([], ["--preview", "--fetch"], ["--fe"]):
            with self.subTest(options=options), self.assertRaises(SystemExit) as exit_code:
                self.invoke(*options)
            self.assertEqual(exit_code.exception.code, 2)

    def test_python_310_reports_runtime_requirement(self) -> None:
        with patch.object(lockfile.sys, "version_info", (3, 10)):
            code, text, error = self.invoke("--preview")
        self.assertEqual((code, text), (2, ""))
        self.assertIn("Python 3.11", error)

    def test_file_type_size_and_io_errors(self) -> None:
        with patch.object(lockfile, "_MAX_LOCK_BYTES", 8):
            self.assertIn("exceeds", self.invoke("--fetch")[2])
        self.lock.unlink()
        self.assertIn("Cannot read lockfile", self.invoke("--preview")[2])
        self.lock.mkdir()
        self.assertIn("regular", self.invoke("--preview")[2])


@unittest.skipUnless(sys.version_info >= (3, 11), "uv.lock requires tomllib on Python 3.11+")
class LockSelectionTests(_LockFixture):
    def test_preview_is_local_and_omits_private_sources(self) -> None:
        before = self.lock.read_bytes()
        code, output, errors = self.invoke("--preview")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("Offline preview only", output)
        self.assertIn("demo-pkg==1.0.0", output)
        self.assertNotIn("private", output)
        self.assertNotIn("test.invalid", output)
        code, output, _ = self.invoke("--preview", "-f", "json")
        result = json.loads(output)
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["reports"], [])
        self.assertEqual(result["releases"], [{"pin": "demo-pkg==1.0.0", "wheel_count": 2}])
        self.assertEqual(
            result["skipped"], {"other_sources": 2, "too_few_wheels": 2, "filtered": 0}
        )
        code, _, message = self.invoke("--fetch", "--only", "private-name")
        self.assertEqual(code, 2)
        self.assertNotIn("private-name", message)
        self.assertEqual(self.invoke("--preview", "-f", "html")[0], 2)
        self.assertIn("<pre>", self.invoke("--preview", "-f", "markdown")[1])
        self.network.assert_not_called()
        self.assertEqual(self.lock.read_bytes(), before)

    def test_ordered_filter_handles_multiple_versions_and_name_variants(self) -> None:
        self.lock.write_text(
            HEADER + package("z") + package(version="1.10") + package(version="1.9")
        )
        result = lockfile.read_lock(self.lock, only=["DEMO.Pkg", "demo_pkg"])
        self.assertEqual([r.pin for r in result.releases], ["demo-pkg==1.9", "demo-pkg==1.10"])
        self.assertEqual(result.filtered, 1)
        for name in ("unknown", "-invalid"):
            with self.subTest(name=name):
                self.assertEqual(self.invoke("--fetch", "--only=" + name)[0], 2)

    def test_bad_entries_block_all_lookups_without_echoing_urls(self) -> None:
        sample = package()
        for malformed in (
            sample,
            sample.replace(SOURCE, ""),
            sample.replace("registry = ", 'git = "private-name", registry = '),
            sample.replace('version = "1.0.0"', "version = 1"),
            sample.replace("wheels =", "wheels = 1\nignored ="),
            sample.replace("wheels =", "wheels = [1, 2]\nignored ="),
            sample.replace(OTHER, FILENAME),
            sample.replace(OTHER, "other-1-py3-none-any.whl"),
            sample.replace(OTHER, "broken.whl"),
            sample.replace(HASH, "private-name"),
            sample.replace(ORIGIN, "https://private-name@example.org/"),
            sample.replace(ORIGIN, "https://files.pythonhosted.org.test.invalid/packages/"),
            sample.replace(ORIGIN, "https://files.pythonhosted.org/packages/%2f"),
        ):
            self.lock.write_text(
                HEADER + package("a") + malformed + (sample if malformed == sample else "")
            )
            with self.subTest(entry=malformed[:70]):
                code, output, error = self.invoke("--fetch")
                self.assertEqual((code, output), (2, ""))
                self.assertNotIn("private-name", error)
        self.network.assert_not_called()

    def test_invalid_structure_does_not_disclose_toml(self) -> None:
        for bad in (
            b"\xff",
            b"private-name =",
            b"version = true",
            b"version = 2",
            b"version = 1\npackage = [1]",
        ):
            self.lock.write_bytes(bad)
            code, text, error = self.invoke("--fetch")
            self.assertEqual((code, text), (2, ""))
            self.assertNotIn("private-name", error)

    def test_revision_is_optional_but_must_be_an_integer_and_packages_unique(self) -> None:
        for revision in ("", "revision = 99"):
            self.lock.write_text("version = 1\n" + revision + package())
            self.assertEqual(self.invoke("--preview")[0], 0)
        for revision in ("true", '"5"', "-1"):
            self.lock.write_text(f"version = 1\nrevision = {revision}\n" + package())
            self.assertIn("revision", self.invoke("--preview")[2])
        empty = package(version="1").partition("wheels =")[0]
        for combined in (empty + package(), package() + empty):
            self.lock.write_text(HEADER + combined)
            self.assertIn("Duplicate", self.invoke("--fetch")[2])
            self.network.assert_not_called()

    def test_empty_or_excessive_selection_never_passes_as_agreement(self) -> None:
        with patch.object(lockfile, "_MAX_RELEASES", 0):
            self.assertIn("--only", self.invoke("--fetch")[2])
        with patch.object(lockfile, "MAX_WHEELS", 1):
            self.assertIn("exceeds", self.invoke("--fetch")[2])
        self.lock.write_text(HEADER + EXCLUDED)
        self.assertEqual(self.invoke("--preview")[0], 0)
        self.assertEqual(self.invoke("--fetch")[0], 2)
        self.network.assert_not_called()

    def test_reports_must_match_the_selection_by_filename(self) -> None:
        plan = lockfile.read_lock(self.lock)
        local = compare([Artifact(f, CONTENT) for f in (FILENAME, OTHER)])
        third = "demo_pkg-1.0.0-py3-none-any.whl"
        wrong = compare([Artifact(f, CONTENT, ORIGIN + f) for f in (FILENAME, third)])
        for invalid in ((), (local,), (wrong,), (wrong, wrong)):
            with self.subTest(reports=invalid), self.assertRaises(InputError):
                lock_report(plan, invalid, "json")

    def test_fetch_runs_real_reader_on_index_bytes_and_checks_only_locked_files(self) -> None:
        windows = CONTENT + b"Requires-Dist: win-only\n"
        entries = [
            {**wheel(FILENAME, windows), "hashes": {"sha256": HASH}},
            {**wheel(OTHER), "hashes": {"sha256": HASH}},
            wheel("demo_pkg-1.0.0-py3-none-any.whl"),
        ]
        bodies = {FILENAME: windows, OTHER: CONTENT}

        def get(host: str, path: str, *args: object) -> bytes:
            if host == "pypi.org":
                self.assertEqual(path, "/simple/demo-pkg/")
                return json.dumps(index(*entries)).encode()
            self.assertEqual(host, "files.pythonhosted.org")
            self.assertTrue(path.endswith(".whl.metadata"))
            return bodies[path.split("/")[-1].removesuffix(".metadata")]

        with patch("wheelaccord.pypi._get", side_effect=get):
            code, output, error = self.invoke("--fetch", "-f", "json")
            self.assertEqual((code, error), (1, ""))
            data = json.loads(output)
            self.assertEqual(data["status"], "differ")
            self.assertEqual(len(data["reports"]), 1)
            self.assertEqual(data["reports"][0]["wheel_count"], 2)
            self.assertNotIn("private-name", output)
            self.assertNotIn("test.invalid", output)
            text = self.invoke("--fetch")[1]
            self.assertIn("win-only", text)
            self.assertIn("Only locked wheels", text)
            page = self.invoke("--fetch", "-f", "html")[1]
            self.assertIn("Only wheels in uv.lock", page)
            embedded = page.split('type="application/json">')[1].split("</script>")[0]
            self.assertEqual(json.loads(embedded), data)
            self.assertIn("<pre>", self.invoke("--fetch", "-f", "markdown")[1])
            entries[0]["hashes"] = {"sha256": "0" * 64}
            self.assertIn("different from lock", self.invoke("--fetch")[2])

    @patch("wheelaccord.lockfile.sleep")
    def test_later_failure_does_not_write_a_partial_report(self, wait: object) -> None:
        self.lock.write_text(HEADER + package() + package("other"))
        output = self.lock.parent / "out.json"
        fixtures = [Artifact(f, CONTENT, ORIGIN + f) for f in (FILENAME, OTHER)]
        with patch(
            "wheelaccord.lockfile.fetch_locked", side_effect=[fixtures, InputError("missing")]
        ):
            code, text, error = self.invoke("--fetch", "-o", str(output))
        self.assertEqual((code, text), (2, ""))
        self.assertIn("other==1.0.0: missing", error)
        self.assertFalse(output.exists())
        wait.assert_called_once_with(1)
        with patch("wheelaccord.lockfile.fetch_locked", return_value=fixtures):
            code, text, _ = self.invoke("--fetch", "--only", "demo-pkg", "-f", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["status"], "agree")
