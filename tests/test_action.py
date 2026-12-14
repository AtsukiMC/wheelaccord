"""Exercise the composite action's runner files without contacting a package index."""

from __future__ import annotations

import io
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import packaging

from tools import action

from .test_compare import LINUX, WINDOWS, artifact
from .test_local import wheel


class ActionTests(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.dist = root / "release wheels"
        self.dist.mkdir()
        self.temp = root / "runner temp"
        self.temp.mkdir()
        self.outputs = root / "outputs"
        self.summary = root / "summary"
        self.win = wheel(self.dist / artifact(WINDOWS).filename)
        wheel(self.dist / artifact(LINUX).filename)
        self.env = {
            "WHEELACCORD_PATH": str(self.dist),
            "GITHUB_OUTPUT": str(self.outputs),
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "RUNNER_TEMP": str(self.temp),
        }

    def invoke(self, download_error: Exception | None = None) -> tuple[int, str]:
        self.outputs.unlink(missing_ok=True)
        errors = io.StringIO()
        before = sys.path.copy()
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(
                action,
                "dependency",
                return_value=Path(packaging.__file__).parent.parent,
                side_effect=download_error,
            ),
            redirect_stdout(io.StringIO()),
            redirect_stderr(errors),
        ):
            code = action.main()
        self.assertEqual(sys.path, before)
        return code, errors.getvalue()

    def assert_completed(self, *, status: str, groups: int) -> None:
        lines = self.outputs.read_text("utf-8").splitlines()
        values = dict(line.split("=", 1) for line in lines)
        self.assertEqual(len(lines), 5)
        self.assertEqual(values["status"], status)
        self.assertEqual(values["wheel-count"], "2")
        self.assertEqual(values["group-count"], str(groups))
        report, html = Path(values["report"]), Path(values["html-report"])
        for output in (report, html):
            self.assertTrue(output.is_absolute() and output.is_relative_to(self.temp))
            self.assertNotIn(b"\r", output.read_bytes())
        data = json.loads(report.read_bytes())
        self.assertEqual(data["status"], status)
        self.assertEqual(len(data["groups"]), groups)
        embedded = re.search(r'type="application/json">(.+?)</script>', html.read_text("utf-8"))
        self.assertIsNotNone(embedded)
        assert embedded is not None
        self.assertEqual(json.loads(embedded[1]), [data])

    def assert_error(self, download_error: Exception | None = None) -> str:
        code, errors = self.invoke(download_error)
        self.assertEqual(code, 2)
        self.assertIn("Wheel Accord:", errors)
        self.assertEqual(self.outputs.read_text("utf-8"), "status=error\n")
        self.assertEqual(list(self.temp.iterdir()), [])
        return errors

    def test_reports_and_counts_for_both_verdicts(self) -> None:
        self.assertEqual(self.invoke(), (0, ""))
        self.assert_completed(status="agree", groups=1)
        wheel(self.win, data=artifact(WINDOWS, "Requires-Dist: pywin32").metadata)
        self.assertEqual(self.invoke(), (1, ""))
        self.assert_completed(status="differ", groups=2)
        self.assertEqual(self.summary.read_text("utf-8").count("### Wheel Accord"), 2)

    def test_recursion_is_opt_in(self) -> None:
        job = self.dist / "Windows job"
        job.mkdir()
        self.win.rename(job / self.win.name)
        self.assertIn("at least two", self.assert_error())
        self.env["WHEELACCORD_RECURSIVE"] = "false"
        self.assertIn("at least two", self.assert_error())
        self.env["WHEELACCORD_RECURSIVE"] = "true"
        self.assertEqual(self.invoke(), (0, ""))
        self.assert_completed(status="agree", groups=1)

    def test_reject_invalid_configuration_before_download(self) -> None:
        with patch.object(action, "check") as check:
            for value in ("", "True", "0", "on", " true", "false\n"):
                with self.subTest(value=value):
                    self.env["WHEELACCORD_RECURSIVE"] = value
                    self.assertIn("recursive", self.assert_error())
            del self.env["WHEELACCORD_RECURSIVE"]
            for key, value in (
                ("WHEELACCORD_PATH", "  "),
                ("RUNNER_TEMP", "dir\nstatus=agree"),
                ("GITHUB_STEP_SUMMARY", ""),
                ("GITHUB_STEP_SUMMARY", str(self.outputs)),
            ):
                with self.subTest(key=key), patch.dict(self.env, {key: value}):
                    self.assert_error()
            with patch.object(sys, "version_info", (3, 9)):
                self.assertIn("3.10", self.assert_error())
            check.assert_not_called()

    def test_bootstrap_reports_unsupported_python_before_importing_the_package(self) -> None:
        errors = io.StringIO()
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(sys, "version_info", (3, 9)),
            patch.object(subprocess, "run") as pip,
            redirect_stderr(errors),
            self.assertRaises(SystemExit) as result,
        ):
            runpy.run_path(action.__file__, run_name="__main__")
        self.assertEqual(result.exception.code, 2)
        self.assertIn("3.10", errors.getvalue())
        self.assertEqual(self.outputs.read_text("utf-8"), "status=error\n")
        pip.assert_not_called()

    def test_bootstrap_only_downloads_one_pinned_dependency(self) -> None:
        with patch.object(subprocess, "run") as pip:
            with self.assertRaisesRegex(ValueError, "exactly one"):
                action.dependency(str(self.temp))
            packaged = self.temp / "packaging-test.whl"
            packaged.touch()
            self.assertEqual(action.dependency(str(self.temp)), packaged)
            command = pip.call_args.args[0]
            self.assertEqual(command[:5], [sys.executable, "-I", "-m", "pip", "--isolated"])
            for flag in ("download", "--only-binary=:all:", "--no-deps", "--require-hashes"):
                self.assertIn(flag, command)
            self.assertEqual(command[-2:], ["-r", str(action.ROOT / "tools" / "packaging.txt")])
            self.assertEqual(pip.call_args.kwargs["cwd"], str(self.temp))
            self.assertTrue(pip.call_args.kwargs["check"])
            self.assertTrue(pip.call_args.kwargs["capture_output"])
            (self.temp / "packaging-extra.whl").touch()
            with self.assertRaisesRegex(ValueError, "exactly one"):
                action.dependency(str(self.temp))

    def test_download_failures_do_not_emit_workflow_commands(self) -> None:
        for error in (
            subprocess.CalledProcessError(1, ["pip"], stderr=b"::error::private"),
            subprocess.TimeoutExpired(["pip"], 120),
            OSError("bad\r\n:::error:::name ##[warning]value"),
        ):
            with self.subTest(error=error):
                message = self.assert_error(error)
                self.assertIn("Cannot download pinned packaging wheel", message)
                self.assertEqual(len(message.splitlines()), 1)
                for text in ("::", "##[", "private"):
                    self.assertNotIn(text, message)

    def test_report_or_summary_failure_removes_partial_files(self) -> None:
        with patch("wheelaccord.render.html_report", side_effect=OSError("viewer missing")):
            self.assertIn("viewer missing", self.assert_error())
        with patch.dict(self.env, {"GITHUB_STEP_SUMMARY": str(self.temp)}):
            self.assert_error()
        with patch.dict(self.env, {"RUNNER_TEMP": str(self.temp / "missing")}):
            self.assert_error()
        self.assertFalse(self.summary.exists())

    def test_unwritable_runner_output_file_still_fails_and_cleans_reports(self) -> None:
        self.env["GITHUB_OUTPUT"] = str(self.temp)
        code, errors = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("Cannot write GITHUB_OUTPUT", errors)
        self.assertFalse(self.summary.exists())
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_large_summary_uses_the_utf8_byte_limit(self) -> None:
        with patch("wheelaccord.render.markdown_report", return_value="輪" * 333_334):
            self.assertEqual(self.invoke(), (0, ""))
        self.assert_completed(status="agree", groups=1)
        self.assertIn("JSON or HTML", self.summary.read_text("utf-8"))
