"""Run the CLI with real local ZIP files and without network access."""

from __future__ import annotations

import base64
import hashlib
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

from wheelaccord import __version__
from wheelaccord.cli import main
from wheelaccord.model import Artifact, InputError
from wheelaccord.render import html_report, json_report

from .test_compare import LINUX, WINDOWS, artifact, compare
from .test_local import wheel


class CLITests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.win = self.root / artifact(WINDOWS).filename
        self.linux = self.root / artifact(LINUX).filename
        wheel(self.linux, data=artifact(LINUX, "Requires-Dist: dep").metadata)
        wheel(self.win, data=artifact(WINDOWS, "Requires-Dist: dep").metadata)

    def invoke(self, *args: str) -> tuple[int, str, str]:
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            result = main(list(args))
        return result, output.getvalue(), errors.getvalue()

    def test_module_entry_point(self) -> None:
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["wheelaccord", "--version"]),
            redirect_stdout(output),
            self.assertRaises(SystemExit) as exc,
        ):
            runpy.run_module("wheelaccord", run_name="__main__")
        self.assertEqual(exc.exception.code, 0)
        self.assertEqual(output.getvalue(), f"wheelaccord {__version__}\n")

    def test_local_agree_differ_incomplete(self) -> None:
        with patch("wheelaccord.cli.fetch_release") as remote:
            status, output, errors = self.invoke("check", str(self.root))
            self.assertEqual((status, errors), (0, ""))
            self.assertIn("AGREE  2 wheels / 1 group", output)
            wheel(self.win, data=artifact(WINDOWS, "Requires-Dist: windows").metadata)
            status, output, errors = self.invoke("check", str(self.win), str(self.linux))
            self.assertEqual((status, errors), (1, ""))
            self.assertIn("DIFFER  2 wheels / 2 groups", output)
            self.assertIn("Only G2: windows", output)
            self.assertIn("Only G1: dep", output)
            status, output, errors = self.invoke("check", str(self.win))
            self.assertEqual((status, output), (2, ""))
            self.assertIn("at least two", errors)
            remote.assert_not_called()

    def test_bad_arguments(self) -> None:
        for args in [[], ["check"], ["check", ".", "-f", "pdf"], ["pypi"]]:
            with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                self.invoke(*args)
            self.assertEqual(exc.exception.code, 2)

    def test_fix_previews_only_differing_local_wheels(self) -> None:
        code, out, err = self.invoke("fix", str(self.root))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("differing local wheels", err)
        wheel(self.win, data=artifact(WINDOWS, "Requires-Dist: windows").metadata)
        code, out, err = self.invoke("fix", "-r", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Dry run", out)
        self.assertIn("windows; sys_platform == 'win32'", out)
        self.assertIn("dep; sys_platform == 'linux'", out)
        output = self.root / "would-overwrite.toml"
        self.assertEqual(self.invoke("fix", str(self.root), "-o", str(output))[0], 2)
        self.assertFalse(output.exists())

    def test_empty_path_does_not_silently_select_the_current_directory(self) -> None:
        with patch("wheelaccord.cli.read_wheels") as read:
            for args in (
                ["check", ""],
                ["check", "--recursive", str(self.root), ""],
                ["check", str(self.root), "-o", ""],
                ["lock", "", "--preview"],
            ):
                with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                    self.invoke(*args)
                self.assertEqual(error.exception.code, 2)
            read.assert_not_called()
            read.return_value = [artifact(LINUX), artifact(WINDOWS)]
            self.assertEqual(self.invoke("check", "-r", ".")[0], 0)
            read.assert_called_once_with([Path(".")], recursive=True)

    def test_redirected_stdout_failure_has_documented_exit_code(self) -> None:
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed_pipe:
            result = subprocess.run(
                [sys.executable, "-m", "wheelaccord", "check", str(self.root)],
                stdout=closed_pipe,
                stderr=subprocess.PIPE,
                timeout=15,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b"wheelaccord:", result.stderr)
        self.assertNotIn(b"Exception ignored", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_recursive_check_but_default_only_reads_immediate_files(self) -> None:
        nested = self.root / "Windows job"
        nested.mkdir()
        self.win.rename(nested / self.win.name)
        self.assertEqual(self.invoke("check", str(self.root))[0], 2)
        status, output, _ = self.invoke("check", "-r", str(self.root))
        self.assertEqual(status, 0)
        self.assertIn("2 wheels", output)

    def test_output_extension_and_explicit_override(self) -> None:
        for suffix, expected in [
            (".JsOn", "{"),
            (".md", "###"),
            (".html", "<!doctype"),
            (".log", "demo-pkg"),
        ]:
            output = self.root / ("report" + suffix)
            self.assertEqual(self.invoke("check", str(self.root), "-o", str(output)), (0, "", ""))
            self.assertTrue(output.read_text(encoding="utf-8").startswith(expected))
        output = self.root / "plain.json"
        self.assertEqual(
            self.invoke("check", str(self.root), "-f", "text", "-o", str(output))[0], 0
        )
        self.assertTrue(output.read_text(encoding="utf-8").startswith("demo-pkg"))

    def test_latest_name_and_unusable_output_before_network(self) -> None:
        with patch("wheelaccord.cli.fetch_latest") as latest:
            for path in (self.win, self.root / "missing" / "out.html"):
                status, _, error = self.invoke("pypi", "demo-pkg", "-o", str(path))
                self.assertEqual(status, 2)
                self.assertIn("Output", error)
            latest.assert_not_called()
            latest.return_value = [artifact(LINUX), artifact(WINDOWS)]
            status, output, _ = self.invoke("pypi", "demo-pkg")
            latest.assert_called_once_with("demo-pkg")
            self.assertEqual(status, 0)
            self.assertIn("demo-pkg==1.0", output)

    def test_output_is_new_utf8_file_even_when_declarations_differ(self) -> None:
        out = self.root / "diff report.json"
        wheel(self.win, data=artifact(WINDOWS, "Requires-Python: >=3.13").metadata)
        args = ["check", str(self.root), "--format", "json", "--output", str(out)]
        self.assertEqual(self.invoke(*args), (1, "", ""))
        content = out.read_bytes()
        self.assertNotIn(b"\r", content)
        report = json.loads(content)
        self.assertEqual((report["status"], report["schema_version"]), ("differ", 1))
        self.assertEqual(report["source"], "local")
        self.assertIsNone(report["groups"][0]["wheels"][0]["metadata_url"])
        self.assertNotIn(str(self.root), content.decode())
        self.assertEqual(self.invoke(*args)[0], 2)
        self.assertEqual(out.read_bytes(), content)
        self.assertEqual(self.invoke("check", str(self.root), "-o", str(self.win))[0], 2)

    def test_pypi_urls_digests_and_missing_extras(self) -> None:
        inputs = [
            artifact(LINUX, "Provides-Extra: gpu", "Requires-Dist: acc; extra=='gpu'"),
            artifact(WINDOWS),
        ]
        remote = [
            Artifact(
                a.filename, a.metadata, "https://files.pythonhosted.org/packages/" + a.filename
            )
            for a in inputs
        ]
        with patch("wheelaccord.cli.fetch_release", return_value=remote) as fetch:
            status, output, errors = self.invoke("pypi", "demo-pkg==1.0", "-f", "json")
            fetch.assert_called_once_with("demo-pkg==1.0")
            self.assertEqual((status, errors), (1, ""))
            report = json.loads(output)
            self.assertEqual(report["source"], "pypi")
            first = report["groups"][0]["wheels"][0]
            self.assertEqual(first["metadata_url"], remote[0].url + ".metadata")
            self.assertEqual(
                first["metadata_sha256"], hashlib.sha256(inputs[0].metadata).hexdigest()
            )
            _, text, _ = self.invoke("pypi", "demo-pkg==1.0")
            self.assertIn("does not declare [gpu]", text)
        with patch("wheelaccord.cli.fetch_release", side_effect=InputError("bad digest")):
            self.assertEqual(
                self.invoke("pypi", "demo-pkg==1.0", "-f", "json"),
                (2, "", "wheelaccord: bad digest\n"),
            )

    def test_reporting_python_exclusion_and_no_observed_change(self) -> None:
        wheel(self.win, data=artifact(WINDOWS, "Requires-Python: >=3.13").metadata)
        self.assertIn("excludes this Python", self.invoke("check", str(self.root))[1])
        wheel(
            self.win, data=artifact(WINDOWS, "Requires-Dist: dep; python_version >= '2'").metadata
        )
        self.assertIn("Declarations still differ", self.invoke("check", str(self.root))[1])

    def test_unsupported_tags_do_not_imply_a_sample_was_tested(self) -> None:
        tag = "pp310-pypy310_pp73-win32"
        with patch(
            "wheelaccord.cli.read_wheels",
            return_value=[artifact(tag), artifact("1-" + tag, "Requires-Dist: needed")],
        ):
            code, text, _ = self.invoke("check", ".")
        self.assertEqual(code, 1)
        self.assertIn("No marker example is available", text)
        self.assertNotIn("No difference found", text)

    def test_markup_in_declaration_cannot_close_html_or_markdown_container(self) -> None:
        # Quoted marker strings may contain punctuation and markup.
        hostile = "Requires-Dist: pkg; os_name == '</script><script>alert(42)</script></pre>'"
        wheel(self.win, data=artifact(WINDOWS, hostile).metadata)
        for fmt in ["markdown", "html"]:
            status, output, errors = self.invoke("check", str(self.root), "-f", fmt)
            self.assertEqual((status, errors), (1, ""))
            self.assertNotIn("<script>alert(42)", output)
            if fmt == "markdown":
                self.assertEqual(output.count("</pre>"), 1)
                self.assertIn("&lt;script&gt;", output)
            else:
                self.assertEqual(output.count("</script>"), 2)
                self.assertIn(r"\u003cscript>", output)

    def test_embedded_reports_match_json_and_csp_hashes(self) -> None:
        report = compare([artifact(LINUX), artifact(WINDOWS)])
        page = html_report([report])
        for tag in ("style", "script"):
            content = page.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0]
            digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", page)
        data = re.search(r'type="application/json">(.+?)</script>', page)
        self.assertIsNotNone(data)
        self.assertEqual(json.loads(data[1]), [json.loads(json_report(report))])
