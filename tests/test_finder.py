"""Verify the downloadable page is deterministic, self-contained and data-only."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from wheelaccord.bundle import snapshot
from wheelaccord.cli import main
from wheelaccord.model import InputError
from wheelaccord.render import standalone_html


class FinderTests(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.day = date(2026, 12, 13)
        self.data = json.dumps(
            {
                "meta": {"api-version": "1.1"},
                "name": "A_Test",
                "files": [
                    {
                        "filename": "a_test-1.2-py3-none-any.whl",
                        "url": "https://example.org/private",
                    },
                    {"filename": "a_test-1.10-cp315-cp315-manylinux_2_17_aarch64.whl"},
                    {"filename": "a_test-1.11-py3-none-any.whl", "yanked": True},
                ],
            }
        ).encode()
        self.path = self.root / "a-test.json"
        self.output = self.root / "class.html"

    def bundle(self, *arguments: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main(["bundle", *arguments, "-o", str(self.output)])
        return result, out.getvalue(), err.getvalue()

    def test_create_custom_finder_from_public_pins(self) -> None:
        with patch("wheelaccord.pypi._index", return_value=self.data) as remote:
            code, message, err = self.bundle("--fetch", "A_Test==1.2")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("2 stable releases", message)
            self.assertEqual(remote.call_args.args[0], "a-test")
            report = self.output.read_text(encoding="utf-8")
            self.assertIn('"selection":["a-test==1.2"]', report)
            self.assertNotIn("example.org", report)
            self.assertEqual(self.bundle("--fetch", "a-test")[0], 2)
            remote.assert_called_once()
            self.assertEqual(self.output.read_text(encoding="utf-8"), report)

    def test_offline_bundle_never_requests_indexes(self) -> None:
        self.path.write_bytes(self.data)
        with patch("wheelaccord.pypi._index") as remote:
            self.assertEqual(self.bundle("--index", str(self.root))[0], 2)
            args = ["--index", str(self.root), "--as-of", self.day.isoformat()]
            self.assertEqual(self.bundle("a-test", *args)[0], 2)
            self.assertEqual(self.bundle(*args)[0], 0)
            remote.assert_not_called()
        self.assertEqual(
            self.output.read_bytes(),
            standalone_html(snapshot(self.root, self.day), finder=True).encode(),
        )

    def test_bundle_preflights_every_query_before_network(self) -> None:
        with patch("wheelaccord.pypi._index") as remote:
            for args in (
                [],
                ["a-test", "--as-of", self.day.isoformat()],
                ["a-test", "b==1.0a1"],
                ["a-test", "a_test==2"],
                ["a-test", "x" * 505 + "==1-1"],
                ["a-test", "pkg @ https://private.example/pkg.whl"],
                [f"p{i}" for i in range(26)],
            ):
                with self.subTest(args=args):
                    self.assertEqual(self.bundle("--fetch", *args)[0], 2)
                    self.assertFalse(self.output.exists())
            with self.assertRaises(SystemExit):
                self.bundle("--fe", "a-test")
            remote.assert_not_called()
            remote.side_effect = [self.data, InputError("timeout")]
            self.assertEqual(self.bundle("--fetch", "a-test", "b")[0], 2)
            self.assertFalse(self.output.exists())

    def test_complete_offline_table_and_browser_integers(self) -> None:
        self.path.write_bytes(self.data)
        data = snapshot(self.root, self.day)
        self.assertEqual(data["date"], "2026-12-13")
        self.assertEqual(data["targets"][-1], "linux-arm64")
        self.assertEqual(data["pythons"][-1], "3.15")
        self.assertEqual(data["projects"], {"a-test": [("1.2", 2**48 - 1), ("1.10", 2**47)]})
        page = standalone_html(data, finder=True)
        self.assertEqual(standalone_html(snapshot(self.root, self.day), finder=True), page)
        self.assertNotIn("example.org", page)
        self.assertNotIn(".whl", page)
        for tag in ("script", "style"):
            code = re.findall(f"<{tag}>(.*?)</{tag}>", page, re.DOTALL)
            self.assertEqual(len(code), 1)
            digest = base64.b64encode(hashlib.sha256(code[0].encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", page)
        self.assertIn("default-src 'none'", page)

    def test_never_inject_or_reprocess_snapshot_strings(self) -> None:
        text = "</script><script>throw 42</script>__STYLE_HASH__"
        page = standalone_html({"abc": text}, finder=True)
        self.assertNotIn(text, page)
        self.assertEqual(page.count("</script>"), 2)
        data = page.partition('id="data">')[2].partition("</script>")[0]
        self.assertEqual(json.loads(data), {"abc": text})

    def test_incomplete_and_duplicate_sources_are_errors(self) -> None:
        with self.assertRaisesRegex(InputError, "No stable releases"):
            snapshot(self.root, self.day)
        self.path.write_bytes(self.data)
        with patch("wheelaccord.bundle.MAX_BYTES", 8), self.assertRaisesRegex(InputError, "large"):
            snapshot(self.root, self.day)
        second = self.root / "a_test.json"
        second.write_bytes(self.data)
        with self.assertRaisesRegex(InputError, "Duplicate"):
            snapshot(self.root, self.day)
        if os.name == "posix":
            second.unlink()
            second.symlink_to(self.path)
            with self.assertRaisesRegex(InputError, "regular file"):
                snapshot(self.root, self.day)
        with (
            patch("wheelaccord.bundle.PYTHONS", ("3.9",) * 10),
            self.assertRaisesRegex(InputError, "profiles"),
        ):
            snapshot(self.root, self.day)
