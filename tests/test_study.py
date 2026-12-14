"""Ensure that sampling decisions stay visible in the published results."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packaging.version import Version

from study.measure import measure, select
from study.summarize import summarize, verify_reports
from wheelaccord.model import InputError
from wheelaccord.render import html_report, json_report

from .test_pypi import CONTENT, FILENAME, OTHER, index, wheel


def dated(name: str = FILENAME, upload: str = "2026-11-30T23:59:59.900Z") -> dict[str, object]:
    return {**wheel(name), "upload-time": upload}


class StudyTests(unittest.TestCase):
    def test_cutoff_yanks_prereleases_and_version_order(self) -> None:
        raw = index(
            dated(FILENAME.replace("1.0.0", "1.9")),
            dated(FILENAME.replace("1.0.0", "1.10.post2")),
            dated(FILENAME.replace("1.0.0", "1.10rc4")),
            dated(FILENAME.replace("1.0.0", "1.11.dev0")),
            dated(FILENAME.replace("1.0.0", "2.0"), "2026-12-01T00:00:00Z"),
            {**dated(FILENAME.replace("1.0.0", "3.0")), "yanked": ""},
            {"filename": "demo_pkg-3.0.tar.gz"},
        )
        selected, filtered = select(json.dumps(raw).encode())
        self.assertEqual(selected, Version("1.10.post2"))
        self.assertEqual(len(json.loads(filtered)["files"]), 2)
        with self.assertRaisesRegex(InputError, "UTC"):
            select(json.dumps(index(dated(upload="2026-11-30"))).encode())

    @patch("wheelaccord.pypi._get", side_effect=AssertionError("network access"))
    def test_offline_measurement_verifies_cached_metadata(self, _network: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index").mkdir()
            (root / "metadata").mkdir()
            cache = root / "index/demo-pkg.json"
            with self.assertRaisesRegex(InputError, "No cached index"):
                measure("demo-pkg", root, False)
            cache.write_text(json.dumps(index()))
            self.assertEqual(measure("demo-pkg", root, False)["status"], "no-wheel")
            cache.write_text(json.dumps(index(dated())))
            self.assertEqual(measure("demo-pkg", root, False)["status"], "single")
            cache.write_text(json.dumps(index(dated(), dated(OTHER))))
            with self.assertRaisesRegex(InputError, "No cached metadata"):
                measure("demo-pkg", root, False)
            metadata = root / "metadata" / wheel()["core-metadata"]["sha256"]
            metadata.write_bytes(b"incorrect bytes")
            with self.assertRaisesRegex(InputError, "Invalid cached digest"):
                measure("demo-pkg", root, False)
            metadata.write_bytes(CONTENT)
            reports = []
            result = measure("demo-pkg", root, False, reports=reports)
            self.assertEqual(result["status"], "agree")
            self.assertEqual(result["wheels"], 2)
            self.assertEqual(result["hashes"], 1)
            self.assertEqual(result["groups"], 1)
            rows = [{"project": "demo-pkg", **result}]
            verify_reports(rows, html_report(reports))
            for count, message in [(0, "Missing reports"), (2, "repeated report")]:
                with self.subTest(count=count):
                    with self.assertRaises(InputError):
                        html_report(reports * count)
                    payload = json.dumps([json.loads(json_report(reports[0]))] * count)
                    malformed = f'<script id="data" type="application/json">{payload}</script>'
                    with self.assertRaisesRegex(ValueError, message):
                        verify_reports(rows, malformed)
            with self.assertRaisesRegex(ValueError, "Report mismatch"):
                verify_reports(rows, html_report(reports).replace(FILENAME, "changed.whl"))
            with self.assertRaisesRegex(ValueError, "Report mismatch"):
                verify_reports([{**rows[0], "wheels": 3}], html_report(reports))

    def test_incomplete_projects_do_not_enter_the_denominator(self) -> None:
        counts = summarize(
            [
                {"status": "single"},
                {"status": "no-wheel"},
                {"status": "error"},
                {"status": "agree", "wheels": 10, "hashes": 3, "groups": 1},
                {"status": "differ", "wheels": 4, "hashes": 2, "groups": 2},
            ]
        )
        self.assertEqual(counts["projects"], 5)
        self.assertEqual(counts["wheels_compared"], 14)
        self.assertEqual(counts["incomplete"], 1)
        self.assertEqual(counts["releases_compared"], 2)
        self.assertEqual(counts["multiple_hashes_but_one_group"], 1)
        for groups in [0, 1, 3]:
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                summarize(
                    [
                        {
                            "project": "a",
                            "status": "differ",
                            "wheels": 4,
                            "hashes": 2,
                            "groups": groups,
                        }
                    ]
                )
