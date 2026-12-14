"""Exercise both end-user commands without contacting PyPI."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wheelaccord.cli import main
from wheelaccord.model import InputError


def index(name: str, deadline: float) -> bytes:
    versions = {
        "1.0": "cp312-cp312-win_amd64",
        "2.0": "py3-none-any",
        "3.0": "cp312-cp312-win_amd64",
    }
    if name == "empty":
        versions.clear()
    files = [
        {"filename": f"{name.replace('-', '_')}-{version}-{tags}.whl"}
        for version, tags in versions.items()
    ]
    return json.dumps({"meta": {"api-version": "1.1"}, "name": name, "files": files}).encode()


class PinTests(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.file = self.root / "deps.txt"
        self.copy = self.root / "review.txt"
        self.original = (
            "\ufeff# 日本語\r\n\tMy_Pkg[x, y-z]\t == 1.0\t# keep 1.0\r\n"
            "OTHER==2\n\n# private\nlast==3.0"
        ).encode()
        self.file.write_bytes(self.original)
        self.target = ["--target", "windows-x64", "--python", "3.13"]
        self.accept = ["--accept", "my-pkg==2.0", "--accept", "LAST==2", "-o", str(self.copy)]
        self.remote = self.enter_patch()

    def enter_patch(self):  # TestCase.enterContext is only available in Python 3.11+.
        mocked = patch("wheelaccord.pypi._index", side_effect=index)
        result = mocked.start()
        self.addCleanup(mocked.stop)
        return result

    def invoke(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def pins(self, *args: str) -> tuple[int, str, str]:
        return self.invoke("pins", str(self.file), *self.target, *args)

    def test_find_reports_matches_suggestions_and_missing(self) -> None:
        code, out, err = self.invoke("find", "My_Pkg==1", *self.target)
        self.assertEqual((code, err), (1, ""))
        self.assertIn("my-pkg==2.0", out)
        self.assertIn("my_pkg-2.0-py3-none-any.whl", out)
        self.assertIn("No wheel tags", out)
        code, out, err = self.invoke("find", "Demo==2", *self.target)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Wheel: demo-2.0-py3-none-any.whl", out)
        self.assertNotIn("Review:", out)
        code, out, err = self.invoke("find", "empty", *self.target)
        self.assertEqual((code, err), (1, ""))
        self.assertIn("No non-yanked stable", out)

    def test_find_json_inference_and_preflight(self) -> None:
        report = self.root / "saved.json"
        self.assertEqual(
            self.invoke("find", "demo==2", *self.target, "-o", str(report)), (0, "", "")
        )
        self.assertEqual(json.loads(report.read_bytes())["matches"], ["demo-2.0-py3-none-any.whl"])
        self.remote.reset_mock()
        for destination in (report, self.root / "out.html"):
            self.assertEqual(self.invoke("find", "demo", "-o", str(destination))[0], 2)
        self.remote.assert_not_called()

    def test_preview_does_not_fetch_or_print_comments(self) -> None:
        code, out, err = self.pins("--preview")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("my-pkg==1.0", out)
        self.assertNotIn("private", out)
        _, out, _ = self.pins("--preview", "--only", "MY-pkg", "-f", "json")
        data = json.loads(out)
        self.assertIsNone(data["checks"])
        self.assertEqual(data["selected"], ["my-pkg==1.0"])
        self.assertEqual(data["skipped"], 2)
        self.remote.assert_not_called()

    def test_require_explicit_mode_and_full_network_flag(self) -> None:
        for args in ([], ["--fe"], ["--preview", "--fetch"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.pins(*args)
        self.remote.assert_not_called()

    def test_report_warns_before_changes_and_limits_network(self) -> None:
        code, out, err = self.pins("--fetch", "--only", "last")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual([call.args[0] for call in self.remote.call_args_list], ["last"])
        self.assertIn("last==2.0  [major or epoch change]  [downgrade]", out)
        self.assertIn("--accept", out)
        self.assertNotIn("my-pkg", out)
        code, out, err = self.pins("--fetch", "--only", "other")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("other==2  match", out)
        self.assertNotIn("--accept", out)
        self.assertEqual(self.file.read_bytes(), self.original)
        self.assertFalse(self.copy.exists())

    def test_approved_copy_changes_only_version_spans(self) -> None:
        code, out, err = self.pins("--fetch", *self.accept)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Wrote a review copy", out)
        self.assertNotIn("private", out)
        self.assertEqual(self.file.read_bytes(), self.original)
        self.assertEqual(
            self.copy.read_bytes(),
            self.original.replace(b"== 1.0", b"== 2.0").replace(b"==3.0", b"==2.0"),
        )
        if os.name == "posix":
            self.assertEqual(self.copy.stat().st_mode & 0o077, 0)
        self.remote.reset_mock()
        self.assertEqual(self.pins("--fetch", *self.accept)[0], 2)
        self.remote.assert_not_called()

    def test_unselected_entries_are_preserved_and_not_sent(self) -> None:
        code, out, err = self.pins(
            "--fetch",
            "--only",
            "my.Pkg",
            "--accept",
            "my-pkg==2",
            "-o",
            str(self.copy),
            "-f",
            "json",
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([call.args[0] for call in self.remote.call_args_list], ["my-pkg"])
        data = json.loads(out)
        self.assertTrue(data["copy_written"])
        self.assertEqual(data["skipped"], 2)
        self.assertEqual([check["status"] for check in data["checks"]], ["tags"])
        self.assertEqual(self.copy.read_bytes(), self.original.replace(b"== 1.0", b"== 2.0"))

    def test_no_output_on_partial_stale_or_unavailable_approvals(self) -> None:
        for approved in (
            ["--accept", "my-pkg==2"],
            ["--accept", "my-pkg==4", "--accept", "last==2"],
        ):
            code, _, err = self.pins("--fetch", *approved, "-o", str(self.copy))
            self.assertEqual(code, 2)
            self.assertIn("current proposals", err)
            self.assertFalse(self.copy.exists())
        self.file.write_text("empty==1", encoding="utf-8")
        code, _, err = self.pins("--fetch", "--accept", "empty==2", "-o", str(self.copy))
        self.assertEqual(code, 2)
        self.assertIn("No matching alternative", err)
        self.assertFalse(self.copy.exists())

    def test_error_mid_fetch_never_writes_a_partial_proposal(self) -> None:
        self.remote.side_effect = [index("my-pkg", 0), InputError("timeout")]
        self.assertEqual(self.pins("--fetch", *self.accept)[0], 2)
        self.assertFalse(self.copy.exists())
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_storage_failure_cleanup_and_concurrent_creation(self) -> None:
        with patch("wheelaccord.copies.os.fsync", side_effect=OSError("disk full")):
            code, _, err = self.pins("--fetch", *self.accept)
        self.assertEqual(code, 2)
        self.assertIn("disk full", err)
        self.assertEqual(set(self.root.iterdir()), {self.file})
        self.assertEqual(self.file.read_bytes(), self.original)

        with patch(
            "wheelaccord.copies.os.fsync", side_effect=lambda fd: self.copy.write_bytes(b"kept")
        ):
            code, _, err = self.pins("--fetch", *self.accept)
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertEqual(set(self.root.iterdir()), {self.file, self.copy})
        self.assertEqual(self.copy.read_bytes(), b"kept")

    def test_no_write_instructions_if_an_alternative_is_missing(self) -> None:
        self.file.write_bytes(b"empty==1\ndemo==1 # encoding: version 1")
        code, out, _ = self.pins("--fetch")
        self.assertEqual(code, 1)
        self.assertIn("no matching alternative", out)
        self.assertNotIn("--accept", out)

    def test_reject_incomplete_or_invalid_invocation_before_network(self) -> None:
        for args in (
            ["--preview", *self.accept],
            ["--fetch", "-o", str(self.copy)],
            ["--fetch", "--accept", "other==2"],
            ["--fetch", "--only", "."],
            ["--fetch", "--only", "absent"],
            ["--fetch", "--python", "3.7"],
            ["--fetch", "--accept", "last==2", *self.accept],
            ["--fetch", "--accept", "missing==1", *self.accept],
            ["--fetch", "--accept", "other==2", "-o", str(self.file)],
            ["--fetch", "--only", "last", *self.accept],
        ):
            with self.subTest(args=args):
                self.assertEqual(self.pins(*args)[0], 2)
        self.assertFalse(self.copy.exists())
        self.remote.assert_not_called()

    def test_reject_ambiguous_syntax_even_outside_selection(self) -> None:
        for line in (
            "other>=1",
            "other",
            "other==1.*",
            "other==1.0+local",
            "other==2.0rc1",
            "other[.-]==1",
            "# coding: latin-1",
            "# note\\",
            "-r nested.txt",
            "other==1; sys_platform == 'win32'",
            "other==1 --hash=sha256:abcd",
            "other==1 \\",
            "other==1#comment",
            "other @ https://secret@example.org/a.whl",
            "other==1 # hidden\u2028other==2",
            "Other==1\nother==1",
            "other==1\r#note",
            "--index-url https://secret",
            "pkg==" + "1" * 513,
            "x" * 505 + "==1-1",
        ):
            with self.subTest(line=line):
                self.file.write_bytes(f"one==1\n{line}\n".encode())
                code, out, err = self.pins("--fetch", "--only", "one")
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("secret", err)
        self.remote.assert_not_called()

    def test_file_type_size_encoding_and_fetch_limit(self) -> None:
        for content in (b"#comment\n", b"\xff", b" " * (1024 * 1024 + 1)):
            self.file.write_bytes(content)
            self.assertEqual(self.pins("--fetch")[0], 2)
        self.assertEqual(self.invoke("pins", str(self.root), "--fetch")[0], 2)
        self.file.write_bytes(b"".join(f"p{i}==2\n".encode() for i in range(26)))
        self.assertEqual(self.pins("--preview")[0], 0)
        self.assertEqual(self.pins("--fetch")[0], 2)
        self.remote.assert_not_called()
        self.assertEqual(self.pins("--fetch", "--only", "p25")[0], 0)
        self.remote.assert_called_once()
